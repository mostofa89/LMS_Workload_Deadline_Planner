"""Small async load test: N virtual students sign in, then loop over the
student read paths (dashboard, heatmap, calendar, assessments) for D seconds.

    python ops/loadtest.py --base http://127.0.0.1:8000 --users 50 --seconds 60
Reports per-endpoint count, error rate, p50/p95/p99 latency.
"""

from __future__ import annotations

import argparse
import asyncio
import random
import statistics
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import httpx

PATHS = [
    "/api/v1/app/courses",
    "/api/v1/app/workload/week",
    "/api/v1/app/assessments",
    "/api/v1/app/workload/cells",
    "CAL",
]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))] if xs else 0.0


async def user(base: str, n: int, until: float, lat: dict[str, list[float]], err: dict[str, int]) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=30) as c:
        r = await c.post(
            "/api/v1/auth/login", json={"email": f"load{n}@load.example.edu", "password": "Load-password-2026!"}
        )
        if r.status_code != 200:
            err["login"] += 1
            return
        h = {"Authorization": "Bearer " + r.json()["access_token"]}
        while time.monotonic() < until:
            p = random.choice(PATHS)
            if p == "CAL":
                now = datetime.now(UTC)
                p = f"/api/v1/app/calendar-events?start={now.isoformat()}&end={(now + timedelta(days=35)).isoformat()}".replace(
                    "+", "%2B"
                )
            key = p.split("?")[0]
            t = time.perf_counter()
            r = await c.get(p, headers=h)
            lat[key].append((time.perf_counter() - t) * 1000)
            if r.status_code >= 400:
                err[key] += 1
            await asyncio.sleep(random.uniform(0.5, 1.5))  # think time


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--users", type=int, default=50)
    ap.add_argument("--seconds", type=int, default=60)
    a = ap.parse_args()
    lat: dict[str, list[float]] = defaultdict(list)
    err: dict[str, int] = defaultdict(int)
    until = time.monotonic() + a.seconds
    ids = random.sample(range(2000), a.users)
    await asyncio.gather(*(user(a.base, n, until, lat, err) for n in ids))
    total = sum(len(v) for v in lat.values())
    print(f"virtual users={a.users} duration={a.seconds}s requests={total} throughput={total / a.seconds:.1f} req/s")
    print(f"{'endpoint':38} {'n':>6} {'err':>5} {'p50':>8} {'p95':>8} {'p99':>8} {'mean':>8}  (ms)")
    for k, v in sorted(lat.items()):
        print(
            f"{k:38} {len(v):6d} {err[k]:5d} {pct(v, 50):8.0f} {pct(v, 95):8.0f} {pct(v, 99):8.0f} {statistics.mean(v):8.0f}"
        )
    if err.get("login"):
        print("login failures:", err["login"])


if __name__ == "__main__":
    asyncio.run(main())
