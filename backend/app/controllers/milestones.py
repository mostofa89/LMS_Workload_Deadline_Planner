"""F09 project milestones, dependency validation and audit records."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.controllers.course_access import (
    Principal,
    assessment_or_404,
    ensure_writable,
    require_section,
)
from app.controllers.course_queries import audit
from app.controllers.exceptions import NotFound, ValidationFailed
from app.models import Assessment, Milestone, MilestoneDependency, Section


def milestones(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    """Milestones ordered by date, each with its dependencies and ordering warnings."""
    a = assessment_or_404(db, p, assessment_id)
    ids = [m.id for m in a.milestones]
    deps: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if ids:
        for m, d in db.execute(
            select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
                MilestoneDependency.milestone_id.in_(ids), MilestoneDependency.depends_on_id.in_(ids)
            )
        ):
            deps[m].append(d)
    by_id = {m.id: m for m in a.milestones}
    for prerequisites in deps.values():
        prerequisites.sort(key=lambda mid: (by_id[mid].position, mid))
    return [
        {
            "id": m.id,
            "title": m.title,
            "deliverable": m.deliverable,
            "due_at": m.due_at,
            "weight": m.weight,
            "progress": m.progress,
            "position": m.position,
            "depends_on": deps[m.id],
            "warnings": [
                f"Due before its dependency '{by_id[d].title}'."
                for d in deps[m.id]
                if d in by_id and by_id[d].due_at > m.due_at
            ],
        }
        for m in sorted(a.milestones, key=lambda m: (m.due_at, m.position, m.id))
    ]


def _depends_cycle(
    db: Session, milestone_id: uuid.UUID, depends_on: list[uuid.UUID], siblings: list[uuid.UUID]
) -> bool:
    graph: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for m, d in db.execute(
        select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
            MilestoneDependency.milestone_id.in_(siblings), MilestoneDependency.depends_on_id.in_(siblings)
        )
    ):
        graph[m].add(d)
    graph[milestone_id] = set(depends_on)
    seen: set[uuid.UUID] = set()
    stack = list(depends_on)
    while stack:
        node = stack.pop()
        if node == milestone_id:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(graph[node])
    return False


def _validate_milestone_dependencies(
    project: Assessment, milestone: Milestone | None, depends_on: list[uuid.UUID]
) -> list[uuid.UUID]:
    if len(depends_on) != len(set(depends_on)):
        raise ValidationFailed(status_code=422, message="Duplicate milestone dependencies are not allowed.")
    siblings = [m.id for m in project.milestones]
    if not set(depends_on) <= set(siblings) or (milestone and milestone.id in depends_on):
        raise ValidationFailed(
            status_code=422, message="Dependencies must be other milestones of the same project."
        )
    return siblings


def _replace_milestone_dependencies(db: Session, milestone_id: uuid.UUID, depends_on: list[uuid.UUID]) -> None:
    db.execute(delete(MilestoneDependency).where(MilestoneDependency.milestone_id == milestone_id))
    db.add_all(MilestoneDependency(milestone_id=milestone_id, depends_on_id=d) for d in depends_on)


def save_milestone(
    db: Session,
    p: Principal,
    fields: dict[str, Any],
    *,
    assessment_id: uuid.UUID | None = None,
    milestone_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """Create (assessment_id) or edit (milestone_id) a project milestone; dependencies may not form a loop."""
    milestone = db.get(Milestone, milestone_id) if milestone_id else None
    if milestone_id and milestone is None:
        raise NotFound()
    project_id = milestone.assessment_id if milestone else assessment_id
    if project_id is None:
        raise NotFound()
    a = assessment_or_404(db, p, project_id)

    require_section(db, p, "assessment.update", a.section_id)
    # Serialize sibling position assignment and graph validation on this project.
    # Reload after waiting so the graph includes the preceding writer's changes.
    db.refresh(a, with_for_update=True)
    if milestone is not None:
        db.refresh(milestone)
    section = db.get(Section, a.section_id)
    if section is None:
        raise NotFound()
    ensure_writable(db, section)

    if a.kind != "project":
        raise ValidationFailed(status_code=422, message="Milestones are available for projects.")
    if fields["due_at"] > a.due_at:
        raise ValidationFailed(
            status_code=422, message="A milestone must be due on or before the project's due date."
        )

    changes = fields.copy()
    depends_on = changes.pop("depends_on")
    siblings = _validate_milestone_dependencies(a, milestone, depends_on)
    if milestone is None:
        milestone = Milestone(assessment_id=a.id, position=len(a.milestones))
        db.add(milestone)
    for key, value in changes.items():
        setattr(milestone, key, value)
    db.flush()
    if _depends_cycle(db, milestone.id, depends_on, siblings):
        raise ValidationFailed(
            status_code=422, message="These dependencies would create a loop.", code="DEPENDENCY_CYCLE"
        )
    _replace_milestone_dependencies(db, milestone.id, depends_on)
    audit(
        db,
        p,
        "academic.milestone_saved",
        "academic",
        f"Milestone '{milestone.title}' saved",
        target_type="assessment",
        target_id=a.id,
    )
    db.flush()
    db.refresh(a)
    return milestones(db, p, a.id)
