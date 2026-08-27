"""What an engine is.

Two engines exist and they do genuinely different things — one asks a
market-wide scanner a question, the other downloads bars and works the
readings out itself — but they return the same shape and stamp their name on
the run. Nothing downstream can tell them apart except by reading that stamp.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.models import CatalogField, Rule


class EngineError(RuntimeError):
    """The engine could not answer.

    Raised rather than returned, because a scan that cannot trust its data
    must record a FAILED run — never a shortlist built from whatever fraction
    happened to load first.
    """


@dataclass
class QueryResult:
    """What an engine hands back.

    `rows` maps a ticker to the value of every field asked for. A field the
    source did not populate is absent from the row rather than present as
    None, so the scan's populated-field check has something honest to test.
    """

    rows: dict[str, dict[str, object]]
    names: dict[str, str] = field(default_factory=dict)
    #: Symbol -> why it could not be used. Counted, never silently dropped.
    skipped: dict[str, str] = field(default_factory=dict)
    #: How many symbols the scan actually got usable data for. Under an
    #: unrestricted Market universe this is what the query matched against.
    scanned: int = 0


class Engine(Protocol):
    """The interface both engines satisfy."""

    #: 'library' or 'local'. Stamped on every run.
    name: str

    #: The pinned version of the data library behind this engine. Stamped too,
    #: because "which version produced this shortlist" is the first question
    #: when a morning looks wrong.
    library_version: str

    #: Whether this engine can be asked for the whole market with no symbol
    #: restriction. The local engine cannot: it downloads per symbol, and
    #: "every US stock" is not a thing it can be asked to do.
    supports_market_universe: bool

    def catalog(self) -> list[CatalogField]:
        """Every field this engine supports, with its label, type and units.

        The Filters page builds its inputs from this. Raises `EngineError` if
        the catalog cannot be fetched — a scan with no catalog cannot validate
        its own rules, and guessing is exactly the failure this build is
        written against.
        """
        ...

    def run_query(
        self,
        rules: list[Rule],
        symbols: list[str] | None,
        extra_fields: list[str],
    ) -> QueryResult:
        """Run the rules and return the matching rows WITH their values.

        `symbols` restricts the query to a named universe; None means the
        unrestricted whole market and is only ever passed to an engine whose
        `supports_market_universe` is True.

        `extra_fields` are fields to return alongside the rules' own fields —
        the display columns, not filters.
        """
        ...
