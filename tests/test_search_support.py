"""Search additions: real Flask hooks, offline routes, zero DB/API writes."""
import ast
import gzip
import html
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from urllib.parse import quote, unquote
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flask import Flask, Response, abort, request
from flask_compress import Compress
from werkzeug.datastructures import MultiDict
from search_support import (
    CHANNELS, NAVER_VERIFICATION_CONTENT, NAVER_VERIFICATION_FILENAME,
    PUBLIC_PAGES, apply_metadata, building_exists, page_policy,
    public_building, register_search_support, render_public_building, sitemap_xml,
)

ORIGIN = "https://homenstay.com"


class Tags(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def find(self, tag, **attrs):
        return [a for t, a in self.tags if t == tag and all(a.get(k) == v for k, v in attrs.items())]


def route_namespace():
    """Execute the actual building handler without importing boot/sync code."""
    app = Flask(__name__)
    nodes = ast.parse((ROOT / "app.py").read_text()).body
    route = next(n for n in nodes if isinstance(n, ast.FunctionDef) and n.name == "building_page")
    namespace = {"app": app, "request": request, "abort": abort,
                 "building_exists": building_exists, "get_conn": Mock(),
                 "public_building": public_building, "page_policy": page_policy,
                 "_serve_app_shell": Mock(return_value=Response("<html><head></head><body>existing panel</body></html>"))}
    exec(compile(ast.Module(body=[route], type_ignores=[]), "app.py", "exec"), namespace)
    return app, namespace


def shell_document(record=None):
    """Real shell renderer with empty env and no app boot, APIs or credentials."""
    nodes = ast.parse((ROOT / "app.py").read_text()).body
    shell = next(n for n in nodes if isinstance(n, ast.FunctionDef) and n.name == "_serve_app_shell")
    namespace = {
        "os": SimpleNamespace(environ={}), "unquote": unquote, "quote": quote,
        "Response": Response, "_html": html, "re": re, "SERVER_BOOT_V": "offline",
        "_frontend_html_path": lambda name: ROOT / "static" / name,
        "_default_share_meta": lambda: dict(title="홈앤스테이", description="공개 안내", image="", url=ORIGIN),
        "_building_share_meta": Mock(side_effect=AssertionError("No additional DB query")),
        "_share_text": lambda value, limit: str(value or "")[:limit],
        "_public_base_url": lambda: ORIGIN,
        "_show_unclassified_legend": lambda: False,
        "_inject_asset_version": lambda document: document,
        "_inject_ga4": lambda document: document,
        "render_public_building": render_public_building,
    }
    exec(compile(ast.Module(body=[shell], type_ignores=[]), "app.py", "exec"), namespace)
    response = namespace["_serve_app_shell"](
        record["id"] if record else None, public_record=record)
    return response.get_data(as_text=True)


class SearchSupportTest(unittest.TestCase):
    def test_naver_verification_is_exact_public_content_without_metadata_or_redirect(self):
        app = Flask(__name__)
        register_search_support(app, lambda: ORIGIN)
        # Run the real production static-source guard without importing app boot.
        nodes = ast.parse((ROOT / "app.py").read_text()).body
        guard = next(n for n in nodes if isinstance(n, ast.FunctionDef) and
                     n.name == "_block_unminified_frontend_sources")
        namespace = {"app": app, "request": request, "abort": abort,
                     "_is_hard_blocked_bot": lambda ua: False,
                     "_minified_assets_enabled": lambda: True}
        exec(compile(ast.Module(body=[guard], type_ignores=[]), "app.py", "exec"), namespace)
        expected = ("naver-site-verification: naver424ee1f02530e19bc803c87c887823b6.html").encode()
        self.assertEqual(NAVER_VERIFICATION_CONTENT.encode(), expected)
        route = "/" + NAVER_VERIFICATION_FILENAME
        with app.test_client() as client:
            for ua in ("Mozilla/5.0", "Mozilla/5.0 (compatible; Yeti/1.1; +https://naver.me/spd)"):
                response = client.get(route, headers={"User-Agent": ua})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.mimetype, "text/html")
                self.assertEqual(response.data, expected)
                self.assertNotIn("Location", response.headers)
                self.assertNotIn("Set-Cookie", response.headers)
                response.close()
            self.assertEqual(client.head(route).status_code, 200)
            self.assertEqual(client.get("/naver00000000000000000000000000000000.html").status_code, 404)
            self.assertEqual(client.get("/static/index.html").status_code, 404)
            self.assertNotIn(NAVER_VERIFICATION_FILENAME.encode(), client.get("/sitemap.xml").data)

    def test_all_public_metadata_preserves_entire_body(self):
        for path in PUBLIC_PAGES:
            with self.subTest(path=path):
                source = '<html><head><title>old</title></head><body><main>기존 화면</main><script>let x=1;</script></body></html>'
                result = apply_metadata(source, ORIGIN, page_policy(path, MultiDict()), path)
                self.assertEqual(result.split("<body>", 1)[1], source.split("<body>", 1)[1])
                tags = Tags(result)
                self.assertEqual(len(tags.find("link", rel="canonical")), 1)
                self.assertEqual(len(tags.find("meta", name="description")), 1)
                self.assertEqual(len(tags.find("script", type="application/ld+json")), 1)

    def test_actual_static_pages_keep_styles_scripts_and_body(self):
        for path, filename in (("/listings", "listings.html"), ("/guide", "guide.html"),
                               ("/analysis", "analysis.html"), ("/", "index.html")):
            source = (ROOT / "static" / filename).read_text()
            result = apply_metadata(source, ORIGIN, page_policy(path, MultiDict()), path)
            self.assertEqual(re.split(r"<body\b", result, maxsplit=1)[1],
                             re.split(r"<body\b", source, maxsplit=1)[1])
            self.assertEqual(re.findall(r"<style\b.*?</style>", source, re.S),
                             re.findall(r"<style\b.*?</style>", result, re.S))

    def test_channel_titles_canonicals_and_duplicate_rejection(self):
        for channel, expected in CHANNELS.items():
            args = MultiDict({"channel": channel})
            policy = page_policy("/listings", args)
            self.assertFalse(policy["noindex"])
            self.assertEqual(policy["meta"], expected)
            suffix = "" if channel == "direct" else "?channel=" + channel
            self.assertEqual(policy["canonical_path"], "/listings" + suffix)
        for args in (MultiDict({"channel": "bad"}), MultiDict([("channel", "broker"), ("channel", "auction")]),
                     MultiDict({"channel": "broker", "q": "secret"}), MultiDict({"page": "2"})):
            self.assertTrue(page_policy("/listings", args)["noindex"])

    def test_tokens_and_unknown_params_never_enter_metadata(self):
        for path, args in (("/analysis", MultiDict({"share": "PRIVATE_TOKEN"})),
                           ("/", MultiDict({"building": "15367", "listing": "PRIVATE_TOKEN"})),
                           ("/building/15367", MultiDict({"listing": "PRIVATE_TOKEN"})),
                           ("/reset-password", MultiDict({"token": "PRIVATE_TOKEN"}))):
            policy = page_policy(path, args)
            result = apply_metadata("<html><head></head><body>keep</body></html>", ORIGIN, policy, path)
            self.assertNotIn("PRIVATE_TOKEN", result)
            self.assertNotIn('rel="canonical"', result)
            self.assertNotIn("application/ld+json", result)
            self.assertTrue(Tags(result).find("meta", name="robots", content="noindex, follow"))

    def test_tracking_queries_are_not_canonical_or_structured_data(self):
        policy = page_policy("/guide", MultiDict({"utm_source": "TRACK", "gclid": "CLICK"}))
        self.assertFalse(policy["noindex"])
        result = apply_metadata("<head></head>", ORIGIN, policy, "/guide")
        self.assertNotIn("TRACK", result)
        self.assertNotIn("CLICK", result)
        self.assertIn(ORIGIN + "/guide", result)

    def test_metadata_escapes_content_not_regex_replacements(self):
        policy = {"noindex": False, "canonical_path": "/guide", "meta": ('<bad> \\\\1 " title', 'desc <script>')}
        result = apply_metadata('<head><title>old</title><meta name="description" content="old"></head>', ORIGIN, policy, "/guide")
        self.assertIn("&lt;bad&gt;", result)
        self.assertNotIn("desc <script>", result)
        self.assertEqual(len(Tags(result).find("meta", name="description")), 1)

    def test_sitemap_is_curated_valid_unique_and_without_invented_dates(self):
        root = ElementTree.fromstring(sitemap_xml(ORIGIN))
        namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        urls = [n.text for n in root.findall("s:url/s:loc", namespace)]
        self.assertEqual(len(urls), len(PUBLIC_PAGES) + 2)
        self.assertEqual(len(urls), len(set(urls)))
        for url in urls:
            self.assertTrue(url.startswith(ORIGIN + "/"))
            self.assertNotRegex(url, r"building/|listing=|token=|share=|admin|mypage|api/")
        self.assertEqual(root.findall(".//s:lastmod", namespace), [])

    def test_private_headers_and_gzip_order_with_real_flask(self):
        app = Flask(__name__)
        Compress(app)
        register_search_support(app, lambda: ORIGIN)
        app.add_url_rule("/guide", "guide", view_func=lambda: "<html><head><title>old</title></head><body>" + "안내 " * 900 + "</body></html>")
        app.add_url_rule("/api/private", "private_api", view_func=lambda: ({"private": "unchanged"}, 401))
        app.add_url_rule("/mypage", "mypage", view_func=lambda: "<html><head></head><body>login</body></html>")
        app.add_url_rule("/agent/dashboard", "dashboard", view_func=lambda: ("", 302, {"Location": "/agent/login"}))
        with app.test_client() as client:
            result = client.get("/guide", headers={"Host": "attacker.invalid", "Accept-Encoding": "gzip"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.headers["Content-Encoding"], "gzip")
            document = gzip.decompress(result.data).decode()
            self.assertIn(ORIGIN + "/guide", document)
            self.assertNotIn("attacker.invalid", document)
            result = client.get("/api/private")
            self.assertEqual(result.status_code, 401)
            self.assertEqual(result.json, {"private": "unchanged"})
            self.assertEqual(result.headers["X-Robots-Tag"], "noindex, follow")
            result = client.get("/agent/dashboard")
            self.assertEqual(result.status_code, 302)
            self.assertEqual(result.headers["Location"], "/agent/login")
            self.assertEqual(client.get("/mypage").headers["X-Robots-Tag"], "noindex, follow")
            self.assertEqual(client.get("/sitemap.xml").mimetype, "application/xml")

    def test_building_check_only_reads_and_releases_connection(self):
        conn = Mock()
        conn.cursor.return_value.fetchone.return_value = {"present": 1}
        self.assertTrue(building_exists(lambda: conn, 15367))
        conn.cursor.return_value.execute.assert_called_once_with(
            "SELECT 1 AS present FROM master_buildings WHERE id = %s", [15367])
        conn.commit.assert_not_called()
        conn.cursor.return_value.close.assert_called_once()
        conn.close.assert_called_once()
        conn = Mock()
        conn.cursor.side_effect = RuntimeError("unavailable")
        with self.assertRaises(RuntimeError):
            building_exists(lambda: conn, 15367)
        conn.close.assert_called_once()

    def test_actual_building_route_distinguishes_missing_and_db_outage(self):
        app, namespace = route_namespace()
        connection = namespace["get_conn"].return_value
        connection.cursor.return_value.fetchone.return_value = {"present": 1}
        with app.test_client() as client:
            self.assertEqual(client.get("/building/15367?listing=42").status_code, 200)
            namespace["_serve_app_shell"].assert_called_once_with(15367, 42)
            connection.cursor.return_value.fetchone.return_value = None
            self.assertEqual(client.get("/building/999999999").status_code, 404)
            namespace["get_conn"].side_effect = RuntimeError("unavailable")
            self.assertEqual(client.get("/building/15367").status_code, 503)
            self.assertEqual(namespace["_serve_app_shell"].call_count, 1)

    def test_app_registers_metadata_after_compression(self):
        source = (ROOT / "app.py").read_text()
        self.assertLess(source.index("Compress(app)"), source.index("register_search_support(app, _public_base_url)"))


class SearchContentTest(unittest.TestCase):
    record = {"id": 91, "building_name": "검증용 숙박건물", "road_address": "서울특별시 테스트로 1",
              "jibun_address": "서울특별시 테스트동 1", "main_purps_nm": "숙박시설",
              "use_apr_day": "2020-03-04"}

    def test_public_query_only_reads_explicit_fields_and_closes_on_failure(self):
        conn = Mock()
        conn.cursor.return_value.fetchone.return_value = self.record
        self.assertEqual(public_building(lambda: conn, 91), self.record)
        query, args = conn.cursor.return_value.execute.call_args.args
        self.assertEqual(args, [91])
        self.assertEqual(re.findall(r"\b(?:SELECT|UPDATE|INSERT|DELETE)\b", query), ["SELECT"])
        self.assertNotIn("*", query)
        self.assertNotRegex(query, r"listing|users|phone|email|operating")
        conn.commit.assert_not_called()
        conn.close.assert_called_once()
        conn = Mock()
        conn.cursor.return_value.execute.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            public_building(lambda: conn, 91)
        conn.cursor.return_value.close.assert_called_once()
        conn.close.assert_called_once()

    def test_actual_route_passes_public_record_but_never_for_private_queries(self):
        app, namespace = route_namespace()
        conn = namespace["get_conn"].return_value
        conn.cursor.return_value.fetchone.return_value = self.record
        with app.test_client() as client:
            for suffix in ("", "?utm_source=example"):
                self.assertEqual(client.get("/building/91" + suffix).status_code, 200)
                namespace["_serve_app_shell"].assert_called_with(91, public_record=self.record)
            for suffix in ("?listing=42", "?listing=bad", "?share=secret", "?token=secret",
                           "?auction=4", "?q=private"):
                namespace["_serve_app_shell"].reset_mock()
                self.assertEqual(client.get("/building/91" + suffix).status_code, 200)
                self.assertNotIn("public_record", namespace["_serve_app_shell"].call_args.kwargs)
            conn.cursor.return_value.fetchone.return_value = None
            self.assertEqual(client.get("/building/99999999").status_code, 404)
            namespace["get_conn"].side_effect = RuntimeError("unavailable")
            self.assertEqual(client.get("/building/91").status_code, 503)

    def test_initial_body_uses_existing_panel_not_hidden_or_extra_seo_content(self):
        source = (ROOT / "static/index.html").read_text()
        result = render_public_building(source, self.record)
        panel = re.search(r'<aside class="side-panel open"[^>]*>(.*?)</aside>', result, re.S).group(1)
        for value in self.record.values():
            if isinstance(value, str):
                self.assertIn(value, panel)
        self.assertIn('id="bHeaderCard"', panel)
        self.assertIn('id="bBldgInfoCard"', panel)
        self.assertIn('id="defaultSidePanelTemplate"', result)
        self.assertNotIn("{{BUILDING_", panel)
        self.assertNotIn("<noscript", panel)
        self.assertNotIn('id="bBuildingTitle" hidden', panel)
        self.assertEqual(panel.count('id="bBuildingTitle"'), 1)
        default = re.search(r'<template id="defaultSidePanelTemplate">(.*?)</template>', result, re.S).group(1)
        original = re.search(r'<aside class="side-panel">(.*?)</aside>', source, re.S).group(1)
        self.assertEqual(default, original)
        self.assertNotIn(self.record["building_name"], default)
        # Initial interactive structure is the exact same skeleton used by JS.
        template = re.search(r'<template id="buildingPanelTemplate">(.*?)</template>', source, re.S).group(1)
        expected_ids = {a["id"] for _, a in Tags(template).tags if "id" in a}
        rendered_ids = {a["id"] for _, a in Tags(panel).tags if "id" in a}
        self.assertTrue(expected_ids.issubset(rendered_ids))

    def test_actual_shell_has_public_metadata_and_no_unresolved_environment_keys(self):
        document = shell_document(self.record)
        self.assertIn("검증용 숙박건물 건물정보·실거래", html.unescape(document))
        self.assertIn('data-public-building-id="91"', document)
        for key in ("{{KAKAO_JS_KEY}}", "{{TOUR_API_SERVICE_KEY}}", "{{PAGE_TITLE}}"):
            self.assertNotIn(key, document)
        self.assertNotIn('data-public-building-id=', shell_document())

    def test_escaping_missing_fields_and_fail_closed_missing_template(self):
        source = (ROOT / "static/index.html").read_text()
        result = render_public_building(source, {
            "id": 91, "building_name": '</h1><script>alert("x")</script>',
            "road_address": '"><img src=x onerror=alert(1)>',
            "jibun_address": None, "main_purps_nm": None, "use_apr_day": None,
            "phone": "DO_NOT_RENDER_PHONE", "private_report": "PRIVATE_REPORT",
        })
        self.assertIn("&lt;script&gt;", result)
        self.assertNotIn('<script>alert("x")', result)
        self.assertNotIn("DO_NOT_RENDER_PHONE", result)
        self.assertNotIn("PRIVATE_REPORT", result)
        with self.assertRaises(ValueError):
            render_public_building("<html></html>", self.record)

    def test_educational_routes_have_static_content_sources_and_unique_metadata(self):
        nodes = ast.parse((ROOT / "app.py").read_text()).body
        app = Flask(__name__)
        namespace = {"app": app, "_serve_static_html": lambda name: (ROOT / "static" / name).read_text()}
        funcs = [n for n in nodes if isinstance(n, ast.FunctionDef) and n.name in
                 ("learn_lodging_transactions_page", "learn_lodging_auctions_page")]
        self.assertEqual(len(funcs), 2)
        exec(compile(ast.Module(body=funcs, type_ignores=[]), "app.py", "exec"), namespace)
        register_search_support(app, lambda: ORIGIN)
        titles = set()
        with app.test_client() as client:
            for path in ("/learn/lodging-transactions", "/learn/lodging-auctions"):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                document = response.get_data(as_text=True)
                tags = Tags(document)
                titles.add(re.search("<title>(.*?)</title>", document).group(1))
                self.assertEqual(len(tags.find("h1")), 1)
                self.assertGreaterEqual(len(tags.find("h2")), 5)
                self.assertIn("2026-12-01", document)
                self.assertIn("투자·법률 판단을 대체하지 않습니다", document)
                self.assertEqual(tags.find("link", rel="canonical")[0]["href"], ORIGIN + path)
                self.assertNotIn('name="robots"', document)
                self.assertTrue(any(a["href"].startswith("https://") for a in tags.find("a")))
        self.assertEqual(len(titles), 2)
        guide = (ROOT / "static/guide.html").read_text()
        for path in ("/learn/lodging-transactions", "/learn/lodging-auctions"):
            self.assertEqual(guide.count('href="' + path + '"'), 1)
            self.assertIn((ORIGIN + path).encode(), sitemap_xml(ORIGIN))


if __name__ == "__main__":
    unittest.main()
