"""Is the database migrated far enough for this build?"""

from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

MIGRATIONS = Path(__file__).resolve().parents[1] / "alembic"


@lru_cache
def known_revisions() -> tuple[str, frozenset[str]]:
    """(the newest migration of this build, all of its migrations)."""
    scripts = ScriptDirectory(str(MIGRATIONS))
    return scripts.get_current_head(), frozenset(r.revision for r in scripts.walk_revisions())


def is_migrated(db: Session) -> bool:
    """A revision that this build does not know comes from a newer build. It counts as migrated:
    during a rolling update and after a rollback, the older pods must keep serving."""
    if not inspect(db.connection()).has_table("alembic_version"):
        return False
    current = db.scalar(text("SELECT version_num FROM alembic_version"))
    head, known = known_revisions()
    return current is not None and (current == head or current not in known)
