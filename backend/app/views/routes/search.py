"""Route for global search."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers.domains import (
    global_search,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import get_principal
from app.views import schemas

# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
# Global search route (header search box).
router = APIRouter(tags=["search"])


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
@router.get("/search", response_model=schemas.SearchOut)
def search(
    q: str = Query(min_length=2, max_length=100), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SearchOut:
    hits = global_search.search(db, p, q)
    db.commit()
    return schemas.SearchOut(query=q, hits=[schemas.SearchHit(**h) for h in hits])
