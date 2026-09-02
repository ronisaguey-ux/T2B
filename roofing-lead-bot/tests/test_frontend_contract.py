import os
import re
import pytest
from app import app, FRONTEND_DIR


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


EXPECTED_PAGES = [
    "index.html",
    "pricing.html",
    "how_it_works.html",
    "consumer.html",
    "contact.html",
    "privacy.html",
    "sms_optin.html",
    "404.html",
    "auth/index.html",
    "app/index.html"
]


def test_canonical_pages_presence():
    """Verify all 10 canonical pages exist and deprecated how-it-works.html is absent."""
    for p in EXPECTED_PAGES:
        path = os.path.join(FRONTEND_DIR, p)
        assert os.path.isfile(path), f"Missing canonical page: {p}"

    assert not os.path.exists(os.path.join(FRONTEND_DIR, "how-it-works.html")), "how-it-works.html should be absent"


def test_unique_titles_and_meta():
    """Verify all 10 pages have unique titles and non-empty meta descriptions."""
    titles = set()
    for p in EXPECTED_PAGES:
        path = os.path.join(FRONTEND_DIR, p)
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()

        title_m = re.search(r"<title>(.*?)</title>", content, re.DOTALL)
        assert title_m, f"Missing title in {p}"
        title = title_m.group(1).strip()
        assert title not in titles, f"Duplicate title in {p}: {title}"
        titles.add(title)

        desc_m = re.search(r'<meta name="description"\s+content="(.*?)"', content)
        assert desc_m and desc_m.group(1).strip(), f"Missing meta description in {p}"

    assert len(titles) == 10


def test_no_cdns_or_remote_fonts():
    """Verify zero external CDN, gstatic, or Google font links exist in HTML files."""
    banned = [
        "cdn.tailwindcss.com",
        "lh3.googleusercontent.com",
        "gstatic.com/labs-code",
        "fonts.googleapis.com",
        "fonts.gstatic.com",
        "Material"
    ]
    for root, _, files in os.walk(FRONTEND_DIR):
        for f in files:
            if f.endswith(".html"):
                path = os.path.join(root, f)
                with open(path, "r", encoding="utf-8") as file:
                    content = file.read()
                for b in banned:
                    assert b not in content, f"Found banned string '{b}' in {path}"


def test_no_inline_scripts():
    """Verify no inline <script> blocks without src exist in HTML files."""
    for root, _, files in os.walk(FRONTEND_DIR):
        for f in files:
            if f.endswith(".html"):
                path = os.path.join(root, f)
                with open(path, "r", encoding="utf-8") as file:
                    content = file.read()
                matches = re.findall(r"<script([^>]*)>(.*?)</script>", content, re.DOTALL)
                for attrs, body in matches:
                    assert "src=" in attrs, f"Inline script without src found in {path}"


def test_zero_inner_html():
    """Verify no innerHTML assignment exists across frontend code."""
    pattern = re.compile(r"\.innerHTML\s*=")
    for root, _, files in os.walk(FRONTEND_DIR):
        for f in files:
            if f.endswith((".html", ".js")):
                path = os.path.join(root, f)
                with open(path, "r", encoding="utf-8") as file:
                    content = file.read()
                assert not pattern.search(content), f"Found innerHTML in {path}"


def test_self_hosted_fonts_exist():
    """Verify self-hosted woff2 fonts exist and styles.css references them locally."""
    fonts_dir = os.path.join(FRONTEND_DIR, "assets", "fonts")
    assert os.path.isdir(fonts_dir), "fonts directory missing"
    woff2_files = [f for f in os.listdir(fonts_dir) if f.endswith(".woff2")]
    assert len(woff2_files) >= 8, f"Expected at least 8 woff2 fonts, got {len(woff2_files)}"

    styles_path = os.path.join(FRONTEND_DIR, "assets", "styles.css")
    with open(styles_path, "r", encoding="utf-8") as f:
        styles = f.read()
    assert "@font-face" in styles
    assert "fonts.googleapis.com" not in styles


def test_api_js_contract():
    """Verify api.js contains no banned pricing strings."""
    api_path = os.path.join(FRONTEND_DIR, "assets", "api.js")
    with open(api_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "29.80" not in content
    assert "unlock_price" not in content


def test_csp_and_cache_control_headers(client):
    """Verify CSP header contains script-src 'self' without unsafe-inline, and static assets are cached."""
    res = client.get("/")
    assert res.status_code == 200
    csp = res.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert res.headers.get("Cache-Control") == "no-cache"

    res_asset = client.get("/assets/styles.css")
    assert res_asset.status_code == 200
    assert "public, max-age=31536000" in res_asset.headers.get("Cache-Control", "")
