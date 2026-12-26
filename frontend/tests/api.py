"""Starts the API for the browser tests on a temporary PostgreSQL with sample data.

playwright.config.ts runs this. The real database is never used, and no email is sent: emails are
written to the log. The log and the sample password are in tests/.data/, emptied at every start.
"""

from __future__ import annotations

import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

API, SITE = sys.argv[1:]
PORT = int(API.rsplit(":", 1)[1])
REPO = Path(__file__).resolve().parents[2]
DATA = Path(__file__).resolve().parent / ".data"
ENV = os.environ | {
    "DATABASE_URL": f"postgresql+psycopg://postgres@127.0.0.1:{PORT + 1}/postgres",
    "JWT_SECRET": secrets.token_hex(32),
    "ENCRYPTION_KEY": secrets.token_hex(32),
    "ENV": "development",
    "DEMO_MODE": "true",
    "SMTP_HOST": "",
    "LOGIN_FREE_ATTEMPTS": "50",  # everyone in the tests shares one address
    "PUBLIC_APP_URL": SITE,
    "API_PUBLIC_URL": API,
    "PYTHONPATH": str(REPO / "backend"),
}


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    shutil.rmtree(DATA, ignore_errors=True)
    DATA.mkdir()
    database = str(DATA / "postgres")
    with open(DATA / "api.log", "w") as log:
        def run(*command: str) -> None:
            subprocess.run(command, check=True, cwd=REPO, env=ENV, stdout=log, stderr=log)

        run("initdb", "-D", database, "-U", "postgres", "-A", "trust", "-E", "UTF8", "--locale=C")
        server = subprocess.Popen(["postgres", "-D", database, "-p", str(PORT + 1), "-c", "listen_addresses=127.0.0.1",
                                   "-c", "unix_socket_directories=", "-c", "fsync=off"], stdout=log, stderr=log)
        try:
            while subprocess.run(["pg_isready", "-q", "-h", "127.0.0.1", "-p", str(PORT + 1)]).returncode:
                if server.poll() is not None:
                    raise SystemExit("The temporary PostgreSQL did not start. See tests/.data/api.log.")
                time.sleep(0.1)
            run(sys.executable, "-m", "alembic", "upgrade", "head")
            seeded = subprocess.run([sys.executable, "backend/scripts/seed_demo.py"], check=True, cwd=REPO, env=ENV,
                                    stdout=subprocess.PIPE, stderr=log, text=True)
            (DATA / "password").write_text(seeded.stdout.split()[-1])
            run(sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT))
        finally:
            server.send_signal(signal.SIGINT)  # stop now, without waiting for open connections
            server.wait()


if __name__ == "__main__":
    main()
