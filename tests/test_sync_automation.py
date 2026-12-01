"""Offline scheduler contracts: no provider, real DB, mail or SMS is used."""
import copy
import ast
import io
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import sync_calendar as cal
import sync_automation as auto
import scheduled_sync
from pathlib import Path


def at(day=1, hour=3, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=cal.KST)


class CalendarTests(unittest.TestCase):
    def test_korea_boundary_uses_local_weekday(self):
        # UTC Sunday is already Monday in Seoul.
        utc = datetime(2026, 12, 6, 18, tzinfo=timezone.utc)
        self.assertEqual(cal.selected_stages("weekly", utc),
                         ["building_registry", "title_info", "building_geocode"])
        self.assertEqual(cal.local_now(utc).weekday(), 0)

    def test_daily_includes_both_trade_families_recent_three_months(self):
        self.assertEqual(cal.selected_stages("daily", at()), list(cal.DAILY))
        for key in cal.DAILY:
            cmd = scheduled_sync.STAGE_MAP[key].command
            self.assertEqual(cmd[cmd.index("--months") + 1], "3")
        self.assertEqual(scheduled_sync._lock_id_for_stage(cal.DAILY[0]),
                         scheduled_sync._lock_id_for_stage(cal.DAILY[1]))

    def test_each_non_trade_runs_once_per_week_and_no_legacy_lodging(self):
        selected = []
        for day in range(7, 13):  # Mon-Sat
            selected.extend(cal.selected_stages("weekly", at(day)))
        self.assertEqual(len(selected), len(set(selected)))
        self.assertNotIn("lodging", selected)
        self.assertNotIn("rural", selected)
        self.assertIn("lodging_promotion", selected)
        self.assertNotIn("building_permits", cal.selected_stages("weekly", at(7)))

    def test_sunday_only_failed_or_deferred_weekly(self):
        old = {"brokers": {"state": "done"}, "stores": {"state": "waiting_quota"},
               "realty": {"state": "failed"}, "transactions": {"state": "failed"},
               "lodging_source_review": {"state": "awaiting_approval"}}
        self.assertEqual(set(cal.selected_stages("weekly", at(6), old)), {"stores", "realty"})
        self.assertEqual(cal.selected_stages("weekly", at(6), {}), [])

    def test_next_run_is_after_now_and_preserves_kst(self):
        self.assertEqual(cal.next_run("daily", at(1, 1)), at(1, 2).isoformat())
        self.assertEqual(cal.next_run("daily", at(1, 2)), at(2, 2).isoformat())
        self.assertEqual(cal.next_run("weekly", at(1), weekday=0), at(7).isoformat())

    def test_naive_input_rejected_legacy_evidence_is_utc(self):
        with self.assertRaises(ValueError):
            cal.local_now(datetime(2026, 12, 1))
        self.assertEqual(cal.parse_time("2026-11-30 18:00:00"), at())

    def test_monitor_has_grace_and_no_historical_alerts(self):
        approved = at(1, 0).isoformat()
        self.assertEqual(cal.monitoring_alerts({}, approved, at(1, 2, 29)), [])
        self.assertEqual(len(cal.monitoring_alerts({}, approved, at(1, 2, 30))), 1)
        self.assertEqual(cal.monitoring_alerts({}, at(1, 4).isoformat(), at(1, 5)), [])

    def test_monitor_records_each_bundle_independently_and_trade_success_age(self):
        records = {"daily": {"started_at": at(1, 2).isoformat(),
                             "last_success_at": at(1, 2).isoformat()},
                   "weekly": {"started_at": at(1).isoformat()}}
        self.assertEqual(cal.monitoring_alerts(records, at(1, 0).isoformat(), at(1, 4)), [])
        alerts = cal.monitoring_alerts(records, at(1, 0).isoformat(), at(2, 4))
        self.assertEqual(len(alerts), 3)
        self.assertTrue(any(a["code"].startswith("trades_stale") for a in alerts))


class ResultTests(unittest.TestCase):
    def test_incomplete_batch_retry_really_collects_and_cannot_invent_success(self):
        for message, state in (
            ("RTMS 조회 실패 (12345, 202612): ReadTimeout", "partial"),
            ("일일캡(8000) 도달 — 체크포인트 저장", "waiting_quota"),
        ):
            with self.subTest(state=state):
                previous_success = "2026-11-29T02:00:00+09:00"
                receipt = {"state": "done", "last_success_at": previous_success}
                collected = []
                def write(_key, value, *_args):
                    nonlocal receipt
                    receipt = copy.deepcopy(value)
                def child(stage, source, on_progress=None, run_control=None):
                    collected.append(stage.key)
                    if stage.key == "transactions":
                        on_progress(message)
                    return 0, ["종료"]
                with patch.object(scheduled_sync, "_acquire_lock", return_value=(object(), object())), \
                     patch.object(scheduled_sync, "_release_lock"), \
                     patch.object(scheduled_sync, "_read_status", side_effect=lambda key: copy.deepcopy(receipt)), \
                     patch.object(scheduled_sync, "_write_initial_status", side_effect=write), \
                     patch.object(scheduled_sync, "_write_status", side_effect=write), \
                     patch.object(scheduled_sync, "_source_busy", return_value=None), \
                     patch.object(scheduled_sync, "_metric_value", return_value=0), \
                     patch.object(scheduled_sync, "_target_value", return_value=None), \
                     patch.object(scheduled_sync, "_write_scheduled_evidence"), \
                     patch.object(scheduled_sync, "_read_legacy_lodging_sync_control", return_value={"enabled": False}), \
                     patch.object(scheduled_sync, "_korea_weekday", return_value=0), \
                     patch.object(scheduled_sync, "_run_stage", side_effect=child):
                    self.assertEqual(scheduled_sync.run(), 1)
                    self.assertEqual(receipt["stages"]["transactions"]["state"], state)
                    self.assertEqual(receipt["last_success_at"], previous_success)
                    good = copy.deepcopy(receipt["stages"]["rural_hanok_trades"])
                    collected.clear()
                    # Both default/manual retry selection must execute the held
                    # collector, without replaying the already-successful one.
                    for source in ("scheduled", "manual"):
                        collected.clear()
                        self.assertEqual(scheduled_sync.run(retry_failures_only=True,
                                                           source=source, orchestrated=True), 1)
                        self.assertEqual(collected, ["transactions"])
                        self.assertEqual(receipt["state"], "partial")
                        self.assertEqual(receipt["stages"]["transactions"]["state"], state)
                        self.assertEqual(receipt["last_success_at"], previous_success)
                        self.assertEqual(receipt["stages"]["rural_hanok_trades"]["last_success_at"],
                                         good["last_success_at"])

    def test_error_outside_tail_prevents_false_success_in_underlying_runner(self):
        writes = []
        def child(stage, source, on_progress=None, run_control=None):
            on_progress("RTMS 조회 실패 (12345, 202612): ReadTimeout")
            return 0, ["마지막 진행 로그만 남음"]
        with patch.object(scheduled_sync, "_acquire_lock", return_value=(object(), object())), \
             patch.object(scheduled_sync, "_release_lock"), \
             patch.object(scheduled_sync, "_read_status", return_value=None), \
             patch.object(scheduled_sync, "_write_initial_status"), \
             patch.object(scheduled_sync, "_write_status", side_effect=lambda k, v, *a: writes.append(copy.deepcopy(v))), \
             patch.object(scheduled_sync, "_source_busy", return_value=None), \
             patch.object(scheduled_sync, "_metric_value", return_value=0), \
             patch.object(scheduled_sync, "_target_value", return_value=None), \
             patch.object(scheduled_sync, "_write_scheduled_evidence"), \
             patch.object(scheduled_sync, "_run_stage", side_effect=child):
            self.assertEqual(scheduled_sync.run(selected_stage="transactions"), 1)
        self.assertEqual(writes[-1]["state"], "partial")
        self.assertIsNone(writes[-1]["last_success_at"])
        self.assertEqual(writes[-1]["stages"]["transactions"]["collection_errors"], 1)

    def test_exit_zero_is_not_enough(self):
        self.assertEqual(auto.normalize_result({}, 0), "failed")
        self.assertEqual(auto.normalize_result({"state": "deferred"}, 0), "deferred")
        self.assertEqual(auto.normalize_result({"state": "done"}, 0), "done")
        self.assertEqual(auto.normalize_result({"state": "done", "output_tail": ["오류 2건"]}, 0), "partial")
        self.assertEqual(auto.normalize_result({"state": "done", "collection_errors": 2}, 0), "partial")
        self.assertEqual(auto.normalize_result({"state": "done", "quota_reached": True}, 0), "waiting_quota")
        self.assertEqual(cal.progress_outcome("[STEP2] 완료 — 신규 0건 (429실패 0)"), None)
        self.assertEqual(cal.progress_outcome("[STEP2] 완료 — 신규 0건 (429실패 2)"), "waiting_quota")
        self.assertEqual(cal.progress_outcome("일일캡(8000) 도달 — 체크포인트 저장"), "waiting_quota")
        self.assertEqual(cal.progress_outcome("RTMS 조회 실패 (12345, 202612): timeout"), "partial")

    def test_quota_and_approval_do_not_become_success(self):
        for line, state in [
            ("HTTP 429", "waiting_quota"),
            ("provider_daily_cap", "waiting_quota"),
            ('{"state": "blocked"}', "awaiting_approval"),
            ('{"state": "skipped"}', "waiting_source"),
        ]:
            self.assertEqual(auto.normalize_result({"state": "done", "output_tail": [line]}, 0), state)

    def test_retry_is_bounded_and_only_resumable_transport_failures(self):
        child = {"stages": {"transactions": {"state": "failed", "output_tail": ["ReadTimeout"]}}}
        scheduler = SimpleNamespace(
            STAGE_MAP=scheduled_sync.STAGE_MAP, run=Mock(return_value=1),
            stage_status_key=scheduled_sync.stage_status_key,
            _read_status=Mock(return_value=child),
        )
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = False
        result = auto.run_stage("transactions", scheduler, stop)
        self.assertEqual(scheduler.run.call_count, 3)
        self.assertEqual(result["attempts"], 3)
        self.assertEqual([c.args[0] for c in stop.wait.call_args_list], [30, 60])
        for message in ("commit ReadTimeout", "psycopg SSL connection closed ReadTimeout"):
            self.assertFalse(auto.transient_retry_allowed("transactions", {"error": message}))
        self.assertFalse(auto.transient_retry_allowed("lodging_promotion", {"error": "ReadTimeout"}))

    def test_unknown_source_and_photos_never_spawn(self):
        for key in ("lodging_source_review", "tourapi_photos"):
            result = auto.run_stage(key, None, None)
            self.assertEqual(result["state"], "waiting_source")

    def test_busy_child_is_deferred_even_if_old_status_says_done(self):
        scheduler = SimpleNamespace(STAGE_MAP=scheduled_sync.STAGE_MAP, run=lambda **kw: 2,
            stage_status_key=scheduled_sync.stage_status_key,
            _read_status=lambda key: {"stages": {"stores": {"state": "done"}}})
        stop = Mock()
        stop.is_set.return_value = False
        self.assertEqual(auto.run_stage("stores", scheduler, stop)["state"], "deferred")

    def test_title_regular_budget_charged_before_provider_and_stops_at_cap(self):
        import sync_title_budget
        import quota_policy
        cmd = scheduled_sync.stage_command(scheduled_sync.STAGE_MAP["title_info"])
        self.assertEqual(cmd[0], "sync_title_budget.py")
        manual = scheduled_sync.stage_command(scheduled_sync.STAGE_MAP["title_info"], "manual")
        self.assertEqual(manual[0], "backfill_title_info.py")
        with patch.object(quota_policy, "claim_building_hub_request") as claim:
            sync_title_budget.reserve_request("https://invalid")
            claim.assert_called_once_with(cap=8000)
        with patch.object(quota_policy, "claim_building_hub_request", side_effect=quota_policy.QuotaExhausted("cap")), \
             redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                sync_title_budget.reserve_request("https://invalid")
            self.assertEqual(error.exception.code, 75)


class FakeDB:
    def __init__(self, acquired=True):
        self.acquired = acquired
        self.statements = []
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def cursor(self):
        return self
    def execute(self, sql, params=None):
        self.statements.append((sql, params))
    def fetchone(self):
        return {"acquired": self.acquired}
    def commit(self):
        pass
    def rollback(self):
        pass


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.records = {}
        self.db = FakeDB()
        self.now = at(1, 4)
        self.calls = []

    def save(self, cur, key, value):
        self.records[key] = copy.deepcopy(value)

    def stage(self, key, scheduler, stop):
        self.calls.append(key)
        return {"state": "done"}

    def run_bundle(self, bundle, stage=None):
        import db
        with patch.object(auto, "activation", return_value=(True, at(1, 0))), \
             patch.object(auto, "local_now", return_value=self.now), \
             patch.object(auto, "read_records", side_effect=lambda cur: copy.deepcopy(self.records)), \
             patch.object(auto, "save", side_effect=self.save), \
             patch.object(auto, "run_stage", side_effect=stage or self.stage), \
             patch.object(db, "get_conn", return_value=self.db):
            return auto.execute(bundle)

    def test_default_cli_is_plan_only_and_denied_execute_is_fail_closed(self):
        with patch("sys.argv", ["sync_automation.py", "--bundle", "daily"]), \
             patch.object(auto, "execute", side_effect=AssertionError("must not execute")), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(auto.main(), 0)
        self.assertIn("awaiting_approval", output.getvalue())
        with patch.object(auto, "activation", return_value=(False, None)):
            with self.assertRaises(RuntimeError):
                auto.execute("daily")

    def test_activation_needs_separate_optin_offset_date_and_deployment(self):
        for env, expected in [
            ({}, False),
            ({"SYNC_AUTOMATION_ENABLED": "1"}, False),
            ({"SYNC_AUTOMATION_ENABLED": "1", "SYNC_AUTOMATION_APPROVED_AT": "bad",
              "REPLIT_DEPLOYMENT": "1"}, False),
            ({"SYNC_AUTOMATION_ENABLED": "1", "SYNC_AUTOMATION_APPROVED_AT": "2026-01-01T00:00:00+09:00",
              "REPLIT_DEPLOYMENT": "1"}, True),
        ]:
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(auto.activation()[0], expected)

    def test_daily_receipt_once_per_korea_date_and_each_stage_separate(self):
        self.assertEqual(self.run_bundle("daily"), 0)
        self.assertEqual(self.calls, list(cal.DAILY))
        self.assertTrue(all("stage:" + key in self.records for key in cal.DAILY))
        self.assertEqual(self.run_bundle("daily"), 0)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.records["daily"]["state"], "done")

    def test_live_lock_wins_over_stale_status(self):
        self.db.acquired = False
        self.assertEqual(self.run_bundle("daily"), 2)
        self.assertFalse(self.calls)
        self.assertFalse(self.records)

    def test_partial_trade_never_advances_last_success(self):
        self.records["daily"] = {"last_success_at": at(1, 0).isoformat()}
        self.assertEqual(self.run_bundle("daily", lambda *args: {"state": "waiting_quota"}), 1)
        self.assertEqual(self.records["daily"]["last_success_at"], at(1, 0).isoformat())

    def test_before_due_never_starts_and_exception_records_failure(self):
        self.now = at(1, 1)
        self.assertEqual(self.run_bundle("daily"), 0)
        self.assertFalse(self.calls)
        self.now = at(1, 4)
        def crash(*args):
            raise RuntimeError("test failure")
        with self.assertRaises(RuntimeError):
            self.run_bundle("daily", crash)
        self.assertEqual(self.records["daily"]["state"], "failed")

    def test_stale_heartbeat_is_not_displayed_running(self):
        old = {"daily": {"state": "running", "heartbeat_at": at(1, 2).isoformat()}}
        self.assertEqual(auto.overview(old, at(1, 4))["bundles"][0]["state"], "stale")
        fresh_but_dead = {"daily": {"state": "running", "heartbeat_at": at(1, 4).isoformat(), "lock_active": False}}
        self.assertEqual(auto.overview(fresh_but_dead, at(1, 4))["bundles"][0]["state"], "stale")

    def test_sunday_executes_only_failed_subset_and_keeps_success(self):
        self.now = at(6, 4)
        self.records["stages"] = {
            "stores": {"state": "waiting_quota"},
            "brokers": {"state": "done"},
            "realty": {"state": "partial"},
        }
        self.assertEqual(self.run_bundle("weekly"), 0)
        self.assertEqual(set(self.calls), {"realty", "stores"})

    def test_stage_rows_and_lock_probe_are_read_only(self):
        cur = Mock()
        cur.fetchall.side_effect = [
            [{"key": "sync_automation:daily",
              "value": '{"state":"running"}', "updated_at": at(1, 3)},
             {"key": "sync_automation:stage:stores",
              "value": '{"state":"running","bundle":"weekly"}', "updated_at": at(1, 3)}],
            [],
        ]
        with patch.object(auto, "local_now", return_value=at(1, 4)):
            records = auto.read_records(cur)
        self.assertFalse(records["daily"]["lock_active"])
        self.assertEqual(records["stages"]["stores"]["state"], "stale")
        self.assertTrue(all(call.args[0].lstrip().startswith("SELECT") for call in cur.execute.call_args_list))

    def test_action_center_alert_enqueue_is_idempotent_and_no_delivery(self):
        import admin_action_center as center
        cur = Mock()
        alerts = [{"code": "missing:daily:2026-12-01", "label": "필수 실거래 실행 누락"}]
        with patch.object(center, "enqueue_immediate") as enqueue, \
             patch.object(center, "dispatch_pending_immediate", side_effect=AssertionError("no sending")):
            auto.enqueue_alerts(cur, alerts, at())
            first = enqueue.call_args.args[2]
            auto.enqueue_alerts(cur, alerts, at(1, 4))
            self.assertEqual(first, enqueue.call_args.args[2])
            self.assertEqual(enqueue.call_args.args[1], "sync_failure")

    def test_admin_route_uses_read_only_evidence_and_is_admin_only(self):
        from flask import Flask, jsonify
        tree = ast.parse(Path("app.py").read_text())
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "admin_sync_automation")
        self.assertTrue(any(isinstance(d, ast.Name) and d.id == "require_admin" for d in fn.decorator_list))
        fn.decorator_list = []
        scope = {"get_conn": lambda: self.db, "jsonify": jsonify, "_SCHEDULED_SYNC_STAGES": ()}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "app.py", "exec"), scope)
        with Flask(__name__).app_context(), patch.object(auto, "read_records", return_value={}):
            payload = scope["admin_sync_automation"]().get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["timezone"], "Asia/Seoul")
        self.assertEqual(len(payload["bundles"]), 2)
        self.assertFalse(self.db.statements)


if __name__ == "__main__":
    unittest.main()
