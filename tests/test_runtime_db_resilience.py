"""DB 단절·통계 종료 경계를 실제 DB와 외부 호출 없이 검증한다."""

import os
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg2

import db

os.environ.setdefault("FLASK_SECRET_KEY", "runtime-resilience-test")
with patch.object(db, "init_db"), patch("threading.Thread.start"):
    import app as app_module


class ConnectionResilienceTests(unittest.TestCase):
    def raw(self):
        conn = MagicMock()
        conn.closed = 0
        return conn

    def test_disconnected_connection_is_replaced_before_any_business_sql(self):
        stale, healthy = self.raw(), self.raw()
        stale.cursor.return_value.__enter__.return_value.execute.side_effect = (
            psycopg2.OperationalError("SSL connection has been closed unexpectedly")
        )
        pool = Mock()
        pool.getconn.side_effect = [stale, healthy]
        self.assertIs(db._checkout_live_connection(pool), healthy)
        pool.putconn.assert_called_once_with(stale, close=True)
        healthy.rollback.assert_called_once_with()

    def test_second_disconnect_is_raised_without_unbounded_retries(self):
        conns = [self.raw(), self.raw()]
        for conn in conns:
            conn.closed = 1
        pool = Mock()
        pool.getconn.side_effect = conns
        with self.assertRaises(psycopg2.InterfaceError):
            db._checkout_live_connection(pool)
        self.assertEqual(pool.getconn.call_count, 2)
        self.assertEqual(pool.putconn.call_count, 2)

    def test_non_connection_error_is_not_retried(self):
        raw = self.raw()
        raw.cursor.return_value.__enter__.return_value.execute.side_effect = (
            psycopg2.ProgrammingError("unexpected SQL configuration")
        )
        pool = Mock()
        pool.getconn.return_value = raw
        with self.assertRaises(psycopg2.ProgrammingError):
            db._checkout_live_connection(pool)
        self.assertEqual(pool.getconn.call_count, 1)
        pool.putconn.assert_called_once_with(raw, close=True)

    def test_retry_never_wraps_caller_writes_or_commit(self):
        raw = self.raw()
        pool = Mock()
        pool.getconn.return_value = raw
        with patch.object(db, "_get_connection_pool", return_value=pool):
            conn = db.get_conn()
            try:
                raw.commit.side_effect = psycopg2.OperationalError("lost commit reply")
                with self.assertRaises(psycopg2.OperationalError):
                    conn.commit()
                self.assertEqual(raw.commit.call_count, 1)
                self.assertEqual(pool.getconn.call_count, 1)
            finally:
                conn.close()

    def test_background_deadlines_are_local_and_foreground_is_unchanged(self):
        for background in (False, True):
            with self.subTest(background=background):
                raw = self.raw()
                pool = Mock()
                pool.getconn.return_value = raw
                slot = threading.BoundedSemaphore(1)
                with (
                    patch.object(db, "_get_connection_pool", return_value=pool),
                    patch.object(db, "_background_connection_slots", slot),
                    patch.object(db._connection_priority, "background", background, create=True),
                ):
                    conn = db.get_conn()
                    conn.close()
                statements = [
                    call.args[0]
                    for call in raw.cursor.return_value.__enter__.return_value.execute.call_args_list
                ]
                if background:
                    self.assertIn("SET LOCAL statement_timeout = '45s'", statements)
                    self.assertIn("SET LOCAL lock_timeout = '3s'", statements)
                    self.assertTrue(slot.acquire(blocking=False))
                else:
                    self.assertEqual(statements, ["SELECT 1"])

    def test_background_setup_failure_returns_connection_and_slot(self):
        raw = self.raw()
        raw.cursor.return_value.__enter__.return_value.execute.side_effect = [
            None, psycopg2.OperationalError("lost during setup"),
        ]
        pool = Mock()
        pool.getconn.return_value = raw
        slot = threading.BoundedSemaphore(1)
        with (
            patch.object(db, "_get_connection_pool", return_value=pool),
            patch.object(db, "_background_connection_slots", slot),
            db.background_connection_priority(),
        ):
            with self.assertRaises(psycopg2.OperationalError):
                db.get_conn()
        pool.putconn.assert_called_once_with(raw, close=True)
        self.assertTrue(slot.acquire(blocking=False))


class StatisticsShutdownTests(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.enterContext(patch.object(app_module, "_MASTER_STATS_STOPPING", self.stop))

    def test_stopping_worker_cannot_schedule_another_thread(self):
        app_module.stop_master_stats_worker()
        with patch.object(app_module.threading, "Thread") as thread:
            self.assertFalse(app_module._master_stats_schedule_revalidation())
        thread.assert_not_called()

    def test_stopping_background_loop_does_not_touch_database(self):
        self.stop.set()
        with patch.object(app_module, "_master_stats_cache_is_valid") as valid:
            app_module._master_stats_background_loop()
        valid.assert_not_called()

    def test_executor_shutdown_is_distinguished_from_calculation_failure(self):
        executor = MagicMock()
        executor.__enter__.return_value.submit.side_effect = RuntimeError(
            "cannot schedule new futures after interpreter shutdown"
        )
        with (
            patch.object(app_module, "ThreadPoolExecutor", return_value=executor),
            self.assertRaises(app_module._MasterStatsStopping),
        ):
            app_module._master_stats_add_parallel_sections({}, {}, [("test", Mock())])

    def test_other_executor_failures_remain_visible(self):
        executor = MagicMock()
        executor.__enter__.return_value.submit.side_effect = RuntimeError("unexpected failure")
        with (
            patch.object(app_module, "ThreadPoolExecutor", return_value=executor),
            self.assertRaisesRegex(RuntimeError, "unexpected failure"),
        ):
            app_module._master_stats_add_parallel_sections({}, {}, [("test", Mock())])

    def test_shutdown_during_rebuild_preserves_published_cache(self):
        cache = {"ts": 1.0, "data": {"existing": "healthy"}, "sections": {}}

        def stop_during_phase(*args):
            self.stop.set()

        with (
            patch.object(app_module, "_MASTER_STATS_CACHE", cache),
            patch.object(app_module, "_master_stats_add_parallel_sections", side_effect=stop_during_phase),
            patch.object(app_module, "_matched_lodging_region_cache", {}),
            self.assertRaises(app_module._MasterStatsStopping),
        ):
            app_module._rebuild_master_stats(force=True)
        self.assertEqual(cache["data"], {"existing": "healthy"})
        self.assertEqual(cache["ts"], 1.0)


if __name__ == "__main__":
    unittest.main()
