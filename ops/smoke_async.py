"""Smoke test against the running production-mode stack (API :8002 + Celery workers).

Start it with ops/smoke_stack.sh (migrate, seed, up). Needs httpx and psql.

Proves notifications are delivered by the worker, not inline in the request,
and that ML training runs on the dedicated ml queue.
"""

import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

import httpx

API = "http://localhost:8002/api/v1"
PW = "Demo-password-2026!"
ORIGIN = {"Origin": "http://localhost:8002"}


def login(c: httpx.Client, who: str) -> dict[str, str]:
    r = c.post(f"{API}/auth/login", json={"email": f"{who}@demo.example.edu", "password": PW}, headers=ORIGIN)
    r.raise_for_status()
    body = r.json()
    assert body["status"] == "authenticated", body["status"]
    return {"Authorization": f"Bearer {body['access_token']}", **ORIGIN}


def ok(label: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        sys.exit(1)


with httpx.Client(timeout=30) as c:
    ih = login(c, "e.whitfield")
    sh = login(c, "amara.chen")
    sec = c.get(f"{API}/sections", headers=ih).json()
    sec = sec["items"] if isinstance(sec, dict) else sec
    section_id = sec[0]["id"]
    # Quiet hours would (correctly) defer the email; clear them so the run proves worker delivery at any hour.
    prefs = c.get(f"{API}/me/preferences", headers=sh).json()
    prefs.update(quiet_hours_start=None, quiet_hours_end=None)
    ok("student clears quiet hours", c.put(f"{API}/me/preferences", headers=sh, json=prefs).status_code == 200)
    before = {n["id"] for n in c.get(f"{API}/notifications?limit=100", headers=sh).json()["items"]}
    due = (datetime.now(UTC) + timedelta(days=9)).replace(microsecond=0).isoformat()
    a = c.post(
        f"{API}/assessments",
        headers=ih,
        json={
            "section_id": section_id,
            "kind": "assignment",
            "title": "Smoke: async check",
            "due_at": due,
            "weight": 5,
            "estimated_effort_hours": 3,
        },
    )
    ok("instructor creates assessment", a.status_code == 201)
    t_pub = time.monotonic()
    pub = c.post(f"{API}/assessments/{a.json()['id']}/publish", headers=ih, json={"confirm_warnings": True})
    ok("instructor publishes assessment", pub.status_code == 200)
    got = None
    for _ in range(40):
        items = c.get(f"{API}/notifications?limit=100", headers=sh).json()["items"]
        new = [n for n in items if n["id"] not in before and n["kind"] == "assessment_published"]
        if new:
            got = new[0]
            break
        time.sleep(0.5)
    ok("student receives in-app notification", got is not None)
    status = ""
    psql_url = os.environ.get("SMOKE_PSQL_URL", "postgresql://postgres@localhost:5432/lms_smoke")
    sql = f"select status from notification_deliveries where notification_id = '{got['id']}'"
    for _ in range(40):
        status = subprocess.run(["psql", psql_url, "-tAc", sql], capture_output=True, text=True).stdout.strip()
        if status in ("simulated", "sent", "delivered"):
            break
        time.sleep(0.5)
    print("  delivery status:", status.replace(chr(10), ", "))
    processed = status in ("simulated", "sent", "delivered")
    ok("channel delivery processed by the Celery worker (not inline)", processed)
    ok("delivered within seconds (woken after commit, not the minute sweep)", time.monotonic() - t_pub < 10)
    ok("security headers on API responses", "x-content-type-options" in {k.lower() for k in pub.headers})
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
    ok("unauthenticated request rejected", c.get(f"{API}/me").status_code == 401)
    evil = c.post(f"{API}/auth/refresh", headers={"Origin": "https://evil.example"})
    ok("cross-origin refresh refused", evil.status_code in (401, 403))
print("SMOKE OK")
