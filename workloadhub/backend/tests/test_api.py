"""API-wide behaviour: the frontend contract, error envelope, request IDs, security headers, rate limits, ops."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.config import get_settings
from app.main import app
from app.middleware import reset_rate_limits
from tests.conftest import API

FRONTEND_CLIENT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "api-remote.ts"
CONTRACT_DOC = Path(__file__).resolve().parents[2] / "docs" / "contract-inventory.md"


def _served() -> set[tuple[str, str]]:
    out = set()
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            out.add((method.upper(), re.sub(r"\{[^}]+\}", "{x}", path.removeprefix("/api/v1"))))
    return out


def _frontend_paths() -> set[str]:
    """Every API path literal in the frontend's API client (the single data layer)."""
    text = FRONTEND_CLIENT.read_text()
    paths = set()
    for literal in re.findall(r"[`\"]((?:\$\{A\})?/[a-z][^`\"]*)[`\"]", text):
        path = literal.replace("${A}", "/app").split("?")[0]
        path = re.sub(r"\$\{[^}]+\}", "{x}", path).rstrip("/")
        if "$" not in path and path != "/app":  # skip the prefix constant and nested template expressions
            paths.add(path)
    return paths


@pytest.mark.skipif(not FRONTEND_CLIENT.exists(), reason="frontend checkout not present")
def test_every_frontend_path_is_served():
    served_paths = {path for _, path in _served()}
    ignored = {"/api/v1"}  # API_BASE itself
    missing = sorted(p for p in _frontend_paths() - ignored if p not in served_paths)
    assert missing == [], f"frontend calls paths the API doesn't serve: {missing}"


@pytest.mark.skipif(not CONTRACT_DOC.exists(), reason="contract inventory not present")
def test_every_inventoried_method_and_route_is_served():
    wanted = set()
    for line in CONTRACT_DOC.read_text().splitlines():
        match = re.match(r"\| `[^`]*` \| (\w+) \| `([^`]+)`", line)
        if match:
            wanted.add((match.group(1), re.sub(r"\{[^}]+\}", "{x}", match.group(2).removeprefix("/api/v1"))))
    assert wanted, "inventory parsed no routes"
    assert sorted(wanted - _served()) == []


def test_openapi_is_generated_with_feature_tags(client):
    schema = client.get(f"{API}/openapi.json").json()
    tags = {t for ops in schema["paths"].values() for op in ops.values() for t in op.get("tags", [])}
    assert {"F01 authentication", "F19 task boards", "F32 machine learning"} <= tags
    assert client.get(f"{API}/docs").status_code == 200


def test_error_envelope_shapes(client, world):
    not_found = client.get(f"{API}/app/courses/00000000-0000-0000-0000-000000000000", headers=world.h(world.student))
    assert not_found.status_code == 404
    error = not_found.json()["error"]
    assert error["code"] == "NOT_FOUND" and error["message"] and error["request_id"]
    invalid = client.post(f"{API}/auth/login", json={"email": "not-an-email"}, headers={"Origin": "http://testserver"})
    assert invalid.status_code == 422
    fields = {f["field"] for f in invalid.json()["error"]["details"]["fields"]}
    assert {"email", "password"} <= fields
    unknown_route = client.get(f"{API}/does-not-exist")
    assert unknown_route.status_code == 404 and unknown_route.json()["error"]["code"] == "NOT_FOUND"


def test_request_id_is_echoed_or_generated(client):
    supplied = client.get("/health", headers={"X-Request-ID": "abc12345-trace"})
    assert supplied.headers["X-Request-ID"] == "abc12345-trace"
    generated = client.get("/health", headers={"X-Request-ID": "bad id!"})
    assert re.fullmatch(r"[0-9a-f]{32}", generated.headers["X-Request-ID"])


def test_security_headers(client):
    r = client.get(f"{API}/auth/demo-mode")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]


def test_oversized_body_rejected(client):
    limit = get_settings().max_request_mb * 1024 * 1024
    r = client.post(
        f"{API}/auth/login", content=b"x", headers={"Content-Length": str(limit + 1), "Origin": "http://testserver"}
    )
    assert r.status_code == 413 and r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_auth_rate_limit(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 3)
    reset_rate_limits()
    try:
        codes = [
            client.post(
                f"{API}/auth/password-reset/request",
                json={"email": f"x{i}@example.com"},
                headers={"Origin": "http://testserver"},
            ).status_code
            for i in range(5)
        ]
    finally:
        reset_rate_limits()
    assert codes[:3] == [202, 202, 202] and codes[3] == 429


def test_health_ready_and_metrics(client):
    assert client.get("/health").json() == {"status": "ok"}
    ready = client.get("/ready")
    assert ready.status_code in (200, 503) and "database" in ready.json()["checks"]
    assert "lms_http_requests_total" in client.get("/metrics").text


def test_sql_injection_input_is_inert(client, world):
    r = client.get(f"{API}/app/directory", params={"q": "' OR 1=1 --"}, headers=world.h(world.instructor))
    assert r.status_code == 200 and r.json() == []
