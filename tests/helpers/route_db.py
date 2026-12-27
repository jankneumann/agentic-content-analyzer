"""Find every API module that opens its own database session.

A module that does ``from src.storage.database import get_db`` keeps its own
reference, so tests must replace it there. A list kept by hand misses new route
files, and those then read whatever database the environment points to.
"""

from __future__ import annotations

import sys

from src.api.app import app  # noqa: F401 - loads every route module
from src.storage.database import get_db

# Found once, before any test replaces something: a replacement that an earlier
# test left behind would otherwise hide its module.
API_GET_DB_TARGETS = sorted(
    f"{name}.get_db"
    for name, module in list(sys.modules.items())
    if name.startswith("src.api.") and getattr(module, "get_db", None) is get_db
)
