"""Background scheduler for term-wide workload and deadline checks."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select

from app.controllers.controls import scan_institution_deadlines
from app.database import SessionLocal
from app.models import Institution

logger = logging.getLogger("workload.deadline_worker")
CHECK_INTERVAL_SECONDS = 3600


def run_nightly_scans() -> int:
    """Run an idempotent full-term scan for every institution; return institution count."""
    db = SessionLocal()
    try:
        institution_ids = list(db.scalars(select(Institution.id)))
        for institution_id in institution_ids:
            scan_institution_deadlines(db, institution_id)
        db.commit()
        return len(institution_ids)
    except Exception:
        db.rollback()
        logger.exception("Nightly deadline scan failed")
        raise
    finally:
        db.close()


def main() -> None:
    """Check hourly and run once per UTC calendar day, including on first startup."""
    logging.basicConfig(level=logging.INFO)
    last_run: str | None = None
    while True:
        day = datetime.now(timezone.utc).date().isoformat()
        if day != last_run:
            try:
                count = run_nightly_scans()
                last_run = day
                logger.info("Nightly deadline scan completed for %s institutions", count)
            except Exception:
                # Retry on the next hour if the database or scan is temporarily unavailable.
                pass
        time.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
