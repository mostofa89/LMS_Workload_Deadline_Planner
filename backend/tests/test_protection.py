"""What every answer of the API gets: security headers, a size limit and a request limit."""

from __future__ import annotations

import pytest

from app import main
from app.config import get_settings


def test_security_headers_on_answers_and_errors(client):
    for path, status in (("/api/health", 200), ("/api/v1/auth/me", 401)):
        response = client.get(path)
        assert response.status_code == status
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert "default-src 'none'" in response.headers["content-security-policy"]
        assert "strict-transport-security" not in response.headers  # only in production, which has HTTPS
    assert "content-security-policy" not in client.get("/docs").headers  # Swagger loads its own scripts


def test_a_request_that_is_too_large_is_refused(client):
    body = b"x" * (get_settings().max_request_mb * 1024 * 1024 + 1)
    response = client.post("/api/v1/auth/login", content=body)
    assert response.status_code == 413
    assert response.json()["code"] == "PAYLOAD_TOO_LARGE"


def test_too_many_requests_in_a_minute(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_requests_per_minute", 3)
    monkeypatch.setattr(main.time, "time", lambda: 60_000_010)
    main._requests.clear()
    one, other = {"Authorization": "Bearer one"}, {"Authorization": "Bearer other"}
    assert [client.get("/api/v1/auth/me", headers=one).status_code for _ in range(4)] == [401, 401, 401, 429]
    refused = client.get("/api/v1/auth/me", headers=one)
    assert refused.json()["code"] == "TOO_MANY_REQUESTS"
    assert 0 < int(refused.headers["retry-after"]) <= 60
    assert client.get("/api/v1/auth/me", headers=other).status_code == 401  # another session isn't held back
    assert client.get("/api/health").status_code == 200
    monkeypatch.setattr(main.time, "time", lambda: 60_000_070)
    assert client.get("/api/v1/auth/me", headers=one).status_code == 401


@pytest.mark.parametrize(("broken", "status", "answer"), [(False, 200, "ready"), (True, 503, "unavailable")])
def test_ready_reports_the_database(client, monkeypatch, broken, status, answer):
    if broken:
        def fail():
            raise OSError("no database")
        monkeypatch.setattr(main.database, "SessionLocal", fail)
    response = client.get("/api/ready")
    assert (response.status_code, response.json()) == (status, {"status": answer})
