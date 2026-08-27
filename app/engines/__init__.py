"""Two engines, one interface.

`SCAN_ENGINE` picks which one runs. Whichever it is, it returns the same shape
and stamps its name on the run, so nothing downstream can tell them apart
except by reading that stamp.

A run says which engine it ASKED for and what that engine answered. It never
quietly falls back to the other one: a shortlist that came from somewhere the
reader did not choose, without saying so, is the wrong-but-plausible result
this build exists to avoid.
"""

from __future__ import annotations

from functools import lru_cache

from app.engines.base import Engine, EngineError, QueryResult

LIBRARY = "library"
LOCAL = "local"
ENGINE_NAMES = (LIBRARY, LOCAL)


@lru_cache(maxsize=2)
def get_engine(name: str) -> Engine:
    """Build the named engine.

    Cached because the library engine caches a fetched catalog on itself and
    re-fetching it per request would be rude to a free endpoint.
    """
    if name == LIBRARY:
        from app.engines.library_engine import LibraryEngine

        return LibraryEngine()
    if name == LOCAL:
        from app.engines.local_engine import LocalEngine

        return LocalEngine()
    raise EngineError(
        f"'{name}' is not an engine. SCAN_ENGINE must be one of: {', '.join(ENGINE_NAMES)}"
    )


def seed_field_names(name: str) -> dict[str, str]:
    """What the given engine calls the three readings the build ships with.

    The mapping is the wrapper module's job, not the rest of the app's. Both
    engines currently agree on these names, on purpose — but the indirection
    is what keeps a rename to one file.
    """
    if name == LIBRARY:
        from app.engines.library_engine import SEED_FIELDS

        return dict(SEED_FIELDS)
    if name == LOCAL:
        from app.engines.local_engine import SEED_FIELDS

        return dict(SEED_FIELDS)
    raise EngineError(f"'{name}' is not an engine")


__all__ = [
    "ENGINE_NAMES",
    "LIBRARY",
    "LOCAL",
    "Engine",
    "EngineError",
    "QueryResult",
    "get_engine",
    "seed_field_names",
]
