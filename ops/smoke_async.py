"""Smoke test against the running stack from ops/smoke_stack.sh (API :8002 + python -m app.worker).

Proves background work runs in the worker, not in the request: a retraining request only queues jobs,
and the worker turns them into new candidate model versions. Also checks a few security basics.
Needs the stack in development demo mode (LMS_DEMO_MODE=true) or LMS_SMOKE_TOKEN for an ml.manage user.
"""

import os
import sys
import time

import httpx

API = os.environ.get("SMOKE_API", "http://localhost:8002/api/v1")
ORIGIN = {"Origin": API.split("/api/")[0]}


def ok(label: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        sys.exit(1)


with httpx.Client(timeout=30) as c:
    token = (
        os.environ.get("LMS_SMOKE_TOKEN")
        or c.post(f"{API}/auth/demo-token", json={"role": "admin"}, headers=ORIGIN).json()["access_token"]
    )
    h = {"Authorization": f"Bearer {token}", **ORIGIN}

    def versions() -> int:
        return sum(m["latestVersion"] or 0 for m in c.get(f"{API}/app/ml/models", headers=h).json())

    before = versions()
    t0 = time.monotonic()
    r = c.post(f"{API}/app/ml/retrain", headers=h)
    ok(
        "retraining request returns at once with queued jobs",
        r.status_code == 200 and all(j["status"] == "queued" for j in r.json()["jobs"]) and time.monotonic() - t0 < 5,
    )
    for _ in range(240):
        if versions() > before:
            break
        time.sleep(1)
    ok("worker trained at least one queued model", versions() > before)
    ok("security headers on API responses", r.headers.get("x-content-type-options") == "nosniff")
    bad = c.post(
        f"{API}/auth/login", json={"email": "amara.chen@demo.example.edu", "password": "wrong"}, headers=ORIGIN
    )
    unknown = c.post(
        f"{API}/auth/login", json={"email": "nobody@demo.example.edu", "password": "wrong"}, headers=ORIGIN
    )
    ok(
        "wrong password and unknown email get the same generic 401",
        bad.status_code == unknown.status_code == 401
        and bad.json()["error"]["message"] == unknown.json()["error"]["message"],
    )
    ok("unauthenticated request rejected", c.get(f"{API}/app/me").status_code == 401)
    ok(
        "cross-origin refresh refused",
        c.post(f"{API}/auth/refresh", headers={"Origin": "https://evil.example"}).status_code in (401, 403),
    )
print("SMOKE OK")
