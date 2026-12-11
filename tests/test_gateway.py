"""Check the dashboard gateway's public routes and static-file boundary."""

import re
from pathlib import Path

import pytest

from foodcat.gateway import create_app

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture
def client():
    return create_app().test_client()


def test_dashboard_and_api_keep_security_headers(client):
    with client.get("/") as page:
        assert page.status_code == 200
        assert b"<title>FoodCat Delivery Operations Dashboard</title>" in page.data
        assert page.headers["Content-Security-Policy"] == "default-src 'self'; frame-ancestors 'none'"
        assert page.headers["Referrer-Policy"] == "no-referrer"
        assert page.headers["X-Content-Type-Options"] == "nosniff"
    for url in ["/api/version", "/api/nonexistent"]:
        with client.get(url) as reply:
            assert reply.headers["Cache-Control"] == "no-store"
            assert reply.headers["X-Content-Type-Options"] == "nosniff"


def test_the_page_renders_server_data_as_text():
    for path in WEB.glob("*.js"):
        source = path.read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert unsafe not in source, path.name


def test_dashboard_assets_are_served_and_logos_are_png(client):
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assets = set(re.findall(r'="/static/([^"]+)"', page))
    assert {"logo.png", "logo-stacked.png", "logo-icon.png", "favicon.png", "app.js", "style.css"} <= assets
    for name in assets:
        with client.get("/static/" + name) as reply:
            assert reply.status_code == 200, name
            if name.endswith(".png"):
                assert reply.data.startswith(b"\x89PNG\r\n\x1a\n")


def test_the_stylesheet_keeps_the_three_colours_of_the_logo():
    css = (WEB / "style.css").read_text(encoding="utf-8").lower()
    for token in ("--navy: #0e1a38;", "--tangerine: #fe5115;", "--amber: #ff9c25;"):
        assert token in css


@pytest.mark.parametrize("path", [
    "/static/../foodcat/inference.py", "/static/%2e%2e/foodcat/inference.py",
    "/static/ml_artifacts/final_model.joblib", "/static/ml_artifacts/feature_information.joblib",
    "/static/ml_artifacts/lime_artifacts.joblib", "/static/ml_artifacts/shap_artifacts.joblib",
    "/static/reference/foodcat_experiment_results.zip", "/static/data/foodcat-held-out-verification.json",
    "/static/.env", "/.env",
])
def test_server_only_files_are_not_public(client, path):
    with client.get(path) as reply:
        assert reply.status_code == 404
        assert reply.get_json() == {"error": "Not Found"}


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/api/user/signup"), ("POST", "/api/user/login"), ("GET", "/api/order/menu"),
    ("POST", "/api/payment/charge"), ("PUT", "/api/delivery/rider"), ("GET", "/api/alerts/inbox"),
    ("POST", "/api/order/admin/cache/down"), ("GET", "/api/monitor"),
])
def test_gateway_no_longer_routes_the_retired_services(client, method, path):
    with client.open(path, method=method) as reply:
        assert reply.status_code == 404
        assert reply.get_json() == {"error": "Not Found"}
