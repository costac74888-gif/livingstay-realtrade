"""복구된 배포 자료와 개발 실행 경계 회귀 검사. 네트워크/DB 접근 없음."""
import ast
import os
from pathlib import Path
import tempfile
import tomllib
import unittest

from address_utils import BjdongMap
from flask import Flask, redirect


ROOT = Path(__file__).resolve().parents[1]


class RecoveryReadinessTests(unittest.TestCase):
    def test_project_run_only_starts_preview(self):
        config = tomllib.loads((ROOT / ".replit").read_text())
        project = next(w for w in config["workflows"]["workflow"] if w["name"] == "Project")
        self.assertEqual(project["tasks"], [
            {"task": "workflow.run", "args": "Start application"},
        ])

    def test_packaged_codes_work_without_ignored_zip(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                codes = BjdongMap("법정동코드_전체자료.zip")
            finally:
                os.chdir(previous)
        self.assertEqual(codes.find_bjdong_cd("11110", "청운동"), "10100")
        self.assertEqual(codes.find_bjdong_cd("46110", "상동"), "15800")
        self.assertIsNone(codes.find_bjdong_cd("11110", "존재하지않는동"))

    def test_explicit_missing_path_is_not_silently_replaced(self):
        with self.assertRaises(FileNotFoundError):
            BjdongMap("/nonexistent/custom-codes.zip")

    def test_current_codes_are_not_replaced_by_legacy_rows(self):
        codes = BjdongMap("법정동코드_전체자료.zip")
        self.assertEqual(codes.find_bjdong_cd("11110", "청운동"), "10100")


class RetiredShortStayPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 실제 라우트 정의만 등록해 앱의 DB 초기화·자동 수집 없이 확인한다.
        tree = ast.parse((ROOT / "app.py").read_text())
        route = next(node for node in tree.body
                     if isinstance(node, ast.FunctionDef)
                     and node.name == "retired_short_stay_page")
        app = Flask(__name__)
        exec(compile(ast.Module(body=[route], type_ignores=[]), "app.py", "exec"),
             {"app": app, "redirect": redirect})
        cls.client = app.test_client()

    def test_old_preview_pages_return_to_existing_home(self):
        for path in ("/hs2", "/hs2/", "/hs2/consumer", "/hs2/owner",
                     "/hs2/consumer/stays/123"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers["Location"], "/")
                self.assertIn("no-store", response.headers["Cache-Control"])

    def test_retired_page_query_is_not_forwarded(self):
        response = self.client.get("/hs2/consumer?next=https://example.invalid/&checkin=2026-10-14")
        self.assertEqual(response.headers["Location"], "/")

    def test_head_redirects_but_old_write_actions_are_not_replayed(self):
        self.assertEqual(self.client.head("/hs2/consumer").status_code, 302)
        self.assertEqual(self.client.post("/hs2/consumer").status_code, 405)

    def test_unrelated_namespaces_are_not_redirected(self):
        self.assertEqual(self.client.get("/hs20/consumer").status_code, 404)


if __name__ == "__main__":
    unittest.main()
