"""Which database constraint an IntegrityError is about.

An IntegrityError can come from any constraint (a unique key, a foreign key, a check). The API
names a cause ("this project code already exists") only when it really is that constraint;
everything else is logged and reported as a general failure.
"""

import re

from sqlalchemy.exc import IntegrityError


def violates_unique(error: IntegrityError, constraint: str, *columns: str) -> bool:
    """True when the error is the unique constraint `constraint` on `columns` ("table.column").

    PostgreSQL names the constraint in its message; SQLite (the tests) lists the columns.
    """
    text = str(error.orig)
    if f'"{constraint}"' in text or f" {constraint}" in text:
        return True
    match = re.search(r"UNIQUE constraint failed: ([\w.]+(?:, [\w.]+)*)", text)
    return bool(columns) and match is not None and match.group(1) == ", ".join(columns)
