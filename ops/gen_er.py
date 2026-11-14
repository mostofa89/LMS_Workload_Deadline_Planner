"""Generate docs/er-diagram.mmd from the SQLAlchemy metadata (the single source of truth).

cd backend && PYTHONPATH=. python ../ops/gen_er.py && mmdc -i ../docs/er-diagram.mmd -o ../docs/er-diagram.svg
"""

from __future__ import annotations

import pathlib

import app.models.models  # noqa: F401  - registers every module's models on Base.metadata
from app.database import Base


def kind(col) -> str:  # type: ignore[no-untyped-def]
    t = type(col.type).__name__.lower()
    for k, v in {
        "uuid": "uuid",
        "string": "string",
        "text": "text",
        "integer": "int",
        "biginteger": "int",
        "smallinteger": "int",
        "boolean": "boolean",
        "datetime": "datetime",
        "date": "date",
        "time": "time",
        "numeric": "decimal",
        "float": "float",
        "jsonb": "json",
        "json": "json",
        "array": "array",
        "largebinary": "bytes",
        "enum": "string",
        "interval": "interval",
    }.items():
        if t.startswith(k):
            return v
    return t


lines = ["erDiagram"]
rels: list[str] = []
for table in sorted(Base.metadata.sorted_tables, key=lambda t: t.name):
    lines.append(f"  {table.name} {{")
    for col in table.columns:
        tag = " PK" if col.primary_key else (" FK" if col.foreign_keys else "")
        lines.append(f"      {kind(col)} {col.name}{tag}")
    lines.append("  }")
    for fk in table.foreign_keys:
        target = fk.column.table.name
        card = "|o--o{" if fk.parent.nullable else "||--o{"
        rels.append(f"  {target} {card} {table.name} : {fk.parent.name}")
out = pathlib.Path(__file__).resolve().parents[1] / "docs" / "er-diagram.mmd"
out.write_text("\n".join(lines + sorted(set(rels))) + "\n")
print(f"{len(Base.metadata.tables)} tables, {len(set(rels))} relationships -> {out}")
