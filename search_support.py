"""Additive search metadata: no data collection, redirects, or visible UI changes."""
from html import escape
import json
import re
from urllib.parse import urlencode
from xml.etree.ElementTree import Element, SubElement, tostring

from flask import Response, request


# Deliberate allowlist: never enumerate listings, accounts, or signed report URLs.
PUBLIC_PAGES = {
    "/": ("대한민국 숙박부동산 데이터 플랫폼 | 홈앤스테이", "숙박시설의 실거래가, 공개 매물과 공매 정보를 지도에서 확인하는 홈앤스테이입니다."),
    "/guide": ("이용안내 · 홈앤스테이", "홈앤스테이의 실거래 조회, 지도, 매물 등록과 분석 도구 이용 방법을 확인하세요."),
    "/listings": ("직거래 매물 목록 · 홈앤스테이", "개인·소유자가 직접 등록한 숙박시설의 공개 직거래 매물을 확인하세요."),
    "/auctions": ("숙박시설 공매목록 · 홈앤스테이", "숙박시설 공매 물건과 최저입찰가, 공고 원문을 확인하세요. 공고의 최신 조건은 원문에서 확인하세요."),
    "/transactions": ("숙박시설 실거래가 조회 · 홈앤스테이", "지역·건물·계약일·면적별 숙박시설 실거래 내역을 조회하고 거래 조건을 비교하세요."),
    "/analysis": ("홈앤스테이 숙박자산 분석 | 부동산투자·임대수익·숙박운영", "숙박자산의 투자·임대·운영 조건을 분석하는 도구입니다. 분석 결과는 입력 조건과 가정에 따라 달라집니다."),
    "/partner": ("파트너 등록 안내 · 홈앤스테이", "홈앤스테이의 부동산 중개·숙박운영·운영지원·금융 파트너 등록 절차를 확인하세요."),
    "/partners-directory": ("파트너 소개 · 홈앤스테이", "홈앤스테이에 공개 등록된 숙박부동산 관련 파트너를 확인하세요."),
    "/notices": ("공지사항 · 홈앤스테이", "홈앤스테이의 서비스 공지와 이용 안내를 확인하세요."),
    "/membership": ("멤버십 · 홈앤스테이", "홈앤스테이 멤버십의 제공 범위와 이용 조건을 확인하세요."),
    "/terms": ("이용약관 · 홈앤스테이", "홈앤스테이 서비스 이용약관을 확인하세요."),
    "/privacy": ("개인정보처리방침 · 홈앤스테이", "홈앤스테이의 개인정보 처리 목적, 보유 및 이용자 권리 안내를 확인하세요."),
}
CHANNELS = {
    "direct": PUBLIC_PAGES["/listings"],
    "broker": ("중개 매물 목록 · 홈앤스테이", "개업공인중개사가 등록한 숙박시설의 공개 중개 매물을 확인하세요."),
    "auction": ("숙박시설 공매 목록 · 홈앤스테이", "숙박시설 공매 목록에서 물건 정보와 최저입찰가, 공고 원문을 확인하세요."),
}
PRIVATE_PREFIXES = (
    "/admin", "/api/", "/agent/", "/operator/", "/loan-consultant/",
    "/lodging-operator/", "/s/", "/unsubscribe",
)
PRIVATE_PATHS = {"/mypage", "/reset-password"}
TRACKING_KEYS = {"gclid", "fbclid", "msclkid"}


def _tracking_key(key):
    return key.startswith("utm_") or key in TRACKING_KEYS


def page_policy(path, args):
    """Return only safe canonical paths; never reflect arbitrary query values."""
    private = path in PRIVATE_PATHS or path.startswith(PRIVATE_PREFIXES)
    building = re.fullmatch(r"/building/[1-9]\d*", path)
    if private:
        return {"noindex": True}
    if path not in PUBLIC_PAGES and not building:
        return None
    keys = [key for key in args if not _tracking_key(key)]
    canonical_path = path
    meta = PUBLIC_PAGES.get(path)
    noindex = bool(keys)
    if path == "/listings":
        channel_values = args.getlist("channel")
        channel = channel_values[0] if len(channel_values) == 1 else None
        valid_channel = channel in CHANNELS
        meta = CHANNELS.get(channel, CHANNELS["direct"])
        noindex = any(k != "channel" for k in keys) or (bool(channel_values) and not valid_channel)
        if valid_channel and channel != "direct":
            canonical_path += "?" + urlencode({"channel": channel})
    return {"noindex": noindex, "canonical_path": canonical_path, "meta": meta}


def _meta_tag(document, key, value, attribute="name"):
    tag = f'<meta {attribute}="{escape(key, quote=True)}" content="{escape(value, quote=True)}">'
    pattern = rf'<meta\b(?=[^>]*\b{attribute}\s*=\s*["\']{re.escape(key)}["\'])[^>]*>'
    if re.search(pattern, document, re.I):
        return re.sub(pattern, lambda _: tag, document, flags=re.I)
    return re.sub(r"</head\s*>", lambda m: tag + "\n" + m.group(), document, count=1, flags=re.I)


def apply_metadata(document, origin, policy, path):
    """Change head metadata only; titles/descriptions contain no request data."""
    meta = policy.get("meta")
    if meta:
        title, description = meta
        document = re.sub(r"<title\b[^>]*>.*?</title\s*>",
                          lambda _: "<title>" + escape(title) + "</title>",
                          document, count=1, flags=re.I | re.S)
        for key, value, attr in (
            ("description", description, "name"), ("og:title", title, "property"),
            ("og:description", description, "property"), ("twitter:title", title, "name"),
            ("twitter:description", description, "name"),
        ):
            document = _meta_tag(document, key, value, attr)
    # Never carry arbitrary request URLs (especially signed tokens) into metadata.
    safe_url = origin + policy.get("canonical_path", "/")
    document = _meta_tag(document, "og:url", safe_url, "property")
    document = re.sub(r'<link\b(?=[^>]*\brel\s*=\s*["\']canonical["\'])[^>]*>',
                      "", document, flags=re.I)
    additions = []
    if policy["noindex"]:
        document = _meta_tag(document, "robots", "noindex, follow")
    else:
        additions.append(f'<link rel="canonical" href="{escape(safe_url, quote=True)}">')
        if meta:
            # No ratings, FAQs, inferred prices, author claims or private records.
            data = {"@context": "https://schema.org", "@type": "WebPage",
                    "name": meta[0], "description": meta[1], "url": safe_url}
            if path == "/":
                data = {"@context": "https://schema.org", "@type": "WebSite",
                        "name": "홈앤스테이", "url": origin + "/"}
            additions.append('<script type="application/ld+json">' +
                             json.dumps(data, ensure_ascii=False).replace("<", "\\u003c") + "</script>")
    if path == "/listings":
        additions.append('<script id="public-search-channels" type="application/json">' +
                         json.dumps(CHANNELS, ensure_ascii=False).replace("<", "\\u003c") + "</script>")
    return re.sub(r"</head\s*>", lambda m: "\n".join(additions) + "\n" + m.group(),
                  document, count=1, flags=re.I)


def building_exists(connection_factory, building_id):
    """Bounded, read-only existence check; errors must not become false 404s."""
    conn = connection_factory()
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 AS present FROM master_buildings WHERE id = %s", [building_id])
        return cur.fetchone() is not None
    finally:
        try:
            if cur is not None:
                cur.close()
        finally:
            conn.close()


def sitemap_xml(origin):
    root = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    paths = list(PUBLIC_PAGES) + ["/listings?channel=broker", "/listings?channel=auction"]
    for path in paths:
        SubElement(SubElement(root, "url"), "loc").text = origin + path
    return tostring(root, encoding="utf-8", xml_declaration=True)


def register_search_support(app, origin_provider):
    @app.get("/sitemap.xml")
    def public_search_sitemap():
        response = Response(sitemap_xml(origin_provider()), mimetype="application/xml")
        response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    @app.after_request
    def public_search_headers(response):
        policy = page_policy(request.path, request.args)
        if policy is None:
            return response
        if policy["noindex"]:
            response.headers["X-Robots-Tag"] = "noindex, follow"
        if response.status_code == 200 and response.mimetype == "text/html" and not response.direct_passthrough:
            response.set_data(apply_metadata(response.get_data(as_text=True), origin_provider(), policy, request.path))
        return response
