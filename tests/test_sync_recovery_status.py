"""Recovery lifecycle checks; no database, API requests or live worker threads."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

import backfill_building_details as details
import backfill_tourapi_images as photos
import sync_brhub


class DetailRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.writes = []
        self.args = SimpleNamespace(
            adopt=False, status_key="test-detail-status", ids=None,
            continuous=False, batch_limit=2, limit=None, sleep=0,
        )
        fixtures = {
            "_read_status": {"return_value": {"state": "running", "run_id": "test-run"}},
            "claim_run": {"return_value": True},
            "still_owner": {"return_value": True},
            "_write_status": {"side_effect": lambda key, state, run: self.writes.append(deepcopy(state))},
            "BjdongMap": {},
            "candidate_page": {"return_value": []},
            "reserve": {"return_value": 1},
            "enrich": {"return_value": {"stages": {"title": {"status": "ok"}}}},
            "due_stages": {"return_value": ["title"]},
        }
        self.mocks = {
            name: self.enterContext(patch.object(details, name, **options))
            for name, options in fixtures.items()
        }
        self.enterContext(patch.object(details.threading, "Thread"))
        self.enterContext(patch.object(details.time, "sleep"))

    def page(self):
        self.mocks["candidate_page"].side_effect = [[{"id": 1, "value": None}], []]

    def test_setup_error_closes_running_lease_as_failed(self):
        self.mocks["BjdongMap"].side_effect = FileNotFoundError("codes unavailable")
        with self.assertRaises(FileNotFoundError):
            details.run(self.args)
        self.assertEqual(self.writes[-1]["state"], "failed")
        self.assertIn("finished_at", self.writes[-1])

    def test_quota_exit_is_not_reported_as_success(self):
        self.page()
        self.mocks["reserve"].side_effect = details.QuotaExhausted("budget reached")
        details.run(self.args)
        self.assertEqual(self.writes[-1]["state"], "waiting_quota")
        self.assertFalse(self.writes[-1]["completed"])
        self.mocks["enrich"].assert_not_called()

    def test_daily_batch_exit_is_paused_not_done(self):
        self.page()
        self.args.batch_limit = 1
        details.run(self.args)
        self.assertEqual(self.writes[-1]["state"], "paused")
        self.assertEqual(self.writes[-1]["stop_reason"], "daily_cap")

    def test_partial_item_failures_are_not_success(self):
        self.page()
        self.mocks["enrich"].return_value = {"stages": {"title": {"status": "failed"}}}
        details.run(self.args)
        self.assertEqual(self.writes[-1]["state"], "partial")
        self.assertEqual(self.writes[-1]["err"], 1)

    def test_normal_completion(self):
        self.page()
        details.run(self.args)
        self.assertEqual(self.writes[-1]["state"], "done")
        self.assertEqual(self.writes[-1]["ok"], 1)

    def test_expired_owner_does_not_overwrite_successor(self):
        self.mocks["still_owner"].return_value = False
        details.run(self.args)
        self.assertEqual(self.writes, [])

    def test_fresh_owner_prevents_second_collector(self):
        self.mocks["claim_run"].return_value = False
        with self.assertRaises(RuntimeError):
            details.run(self.args)
        self.mocks["BjdongMap"].assert_not_called()


class RegistryQuotaRecoveryTests(unittest.TestCase):
    def test_exhausted_quota_returns_complete_result_without_api_calls(self):
        conn = Mock()
        args = SimpleNamespace(
            reset=False, progress_key="test-progress", start_idx=-1, daily_cap=8000,
        )
        with patch.object(sync_brhub, "get_conn", return_value=conn), \
             patch.object(sync_brhub, "_load_codes", return_value=({}, [])), \
             patch.object(sync_brhub, "_get_progress", return_value={
                 "idx": 0, "calls_date": details.korea_today(), "calls_today": 8000,
             }), \
             patch.object(sync_brhub, "_combined_calls_today", return_value=8000), \
             patch.object(sync_brhub, "_load_existing_keys") as load_keys, \
             patch.dict(sync_brhub.os.environ, {sync_brhub.KEY_ENV: "offline-placeholder"}):
            self.assertEqual(sync_brhub.run(args), (False, 0, 0, 8000, "daily_cap"))
        load_keys.assert_not_called()


class PhotoStandaloneRecoveryTests(unittest.TestCase):
    def test_default_admin_child_cannot_invent_a_run(self):
        with patch.object(photos.sys, "argv", [
            "photos", "--status-key", "test-status", "--run-id", "new-run",
        ]), patch.object(photos, "_read_status", return_value={}), \
             patch.object(photos, "claim_standalone_run") as claim, \
             patch.object(photos, "run") as run:
            with self.assertRaises(SystemExit) as error:
                photos.main()
        self.assertEqual(error.exception.code, 75)
        claim.assert_not_called()
        run.assert_not_called()

    def test_explicit_claim_does_not_steal_live_owner(self):
        with patch.object(photos.sys, "argv", [
            "photos", "--claim", "--status-key", "test-status", "--run-id", "new-run",
        ]), patch.object(photos, "claim_standalone_run", return_value=False), \
             patch.object(photos, "run") as run:
            with self.assertRaises(SystemExit) as error:
                photos.main()
        self.assertEqual(error.exception.code, 75)
        run.assert_not_called()

    def test_explicit_claim_allows_fenced_standalone_worker(self):
        status = {"state": "running", "run_id": "new-run"}
        with patch.object(photos.sys, "argv", [
            "photos", "--claim", "--status-key", "test-status", "--run-id", "new-run",
        ]), patch.object(photos, "claim_standalone_run", return_value=True), \
             patch.object(photos, "_read_status", return_value=status), \
             patch.object(photos, "_write_status") as write, \
             patch.object(photos, "run", return_value={"saved": 2}) as run:
            photos.main()
        run.assert_called_once()
        self.assertEqual(write.call_args.args[1]["state"], "done")
        self.assertEqual(write.call_args.args[2], "new-run")

    def test_claim_uses_atomic_stale_guard(self):
        conn = Mock()
        conn.cursor.return_value.fetchone.return_value = {"key": "test-status"}
        with patch.object(photos, "get_conn", return_value=conn):
            self.assertTrue(photos.claim_standalone_run("test-status", "new-run"))
        statement, parameters = conn.cursor.return_value.execute.call_args.args
        self.assertIn("IS DISTINCT FROM 'running'", statement)
        self.assertIn("INTERVAL '5 minutes'", statement)
        self.assertEqual(parameters[0], "test-status")
        conn.commit.assert_called_once()
        conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
