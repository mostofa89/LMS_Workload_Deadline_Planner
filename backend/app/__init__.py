"""LMS Workload & Deadline Planner backend."""

from __future__ import annotations

from typing import Union

import sqlalchemy.util.typing as sa_typing

# Python 3.14 compatibility patch for SQLAlchemy 2.0.40 (Union.__getitem__ changed).
# It lives here, in the package's __init__, so it runs before any model is imported.
try:
    Union.__getitem__((str, int))
except TypeError:

    def _py314_make_union_type(*types):  # type: ignore[no-untyped-def]
        if len(types) == 1:
            return types[0]
        return Union[tuple(types)]

    sa_typing.make_union_type = _py314_make_union_type
