"""The app's own vocabulary.

Everything outside `app/engines/` speaks these types. No module here knows the
name of a data library, which is the whole reason swapping engines is one
file's work.

Typed and described because FastAPI's `/docs` page is generated from them and
that page is the proof the API is real.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class FieldType(str, Enum):
    """What kind of value a catalog field holds.

    The type decides which comparisons the Filters page is allowed to offer
    for that field, which is why a rule is validated against its catalog entry
    rather than against a hard-coded list.
    """

    NUMBER = "number"
    PERCENT = "percent"
    PRICE = "price"
    TEXT = "text"
    BOOL = "bool"
    SET = "set"


NUMERIC_TYPES = {FieldType.NUMBER, FieldType.PERCENT, FieldType.PRICE}


class Comparison(str, Enum):
    """The comparisons a rule can make."""

    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    EQ = "eq"
    NEQ = "neq"
    BETWEEN = "between"
    NOT_BETWEEN = "not_between"
    IN = "in"
    NOT_IN = "not_in"


#: Which comparisons each field type allows. The Filters page reads this so a
#: field can never be offered a comparison its type cannot answer.
ALLOWED_COMPARISONS: dict[FieldType, tuple[Comparison, ...]] = {
    FieldType.NUMBER: (
        Comparison.GT, Comparison.GTE, Comparison.LT, Comparison.LTE,
        Comparison.EQ, Comparison.BETWEEN, Comparison.NOT_BETWEEN,
    ),
    FieldType.PERCENT: (
        Comparison.GT, Comparison.GTE, Comparison.LT, Comparison.LTE,
        Comparison.EQ, Comparison.BETWEEN, Comparison.NOT_BETWEEN,
    ),
    FieldType.PRICE: (
        Comparison.GT, Comparison.GTE, Comparison.LT, Comparison.LTE,
        Comparison.EQ, Comparison.BETWEEN, Comparison.NOT_BETWEEN,
    ),
    FieldType.TEXT: (Comparison.EQ, Comparison.NEQ, Comparison.IN, Comparison.NOT_IN),
    FieldType.BOOL: (Comparison.EQ,),
    FieldType.SET: (Comparison.IN, Comparison.NOT_IN),
}

#: Comparisons that need a low edge and a high edge rather than one value.
TWO_VALUED = {Comparison.BETWEEN, Comparison.NOT_BETWEEN}

#: Comparisons whose value is a list of choices rather than a single value.
LIST_VALUED = {Comparison.IN, Comparison.NOT_IN}


class CatalogField(BaseModel):
    """One field the active engine supports.

    The Filters page builds its inputs from these. A field that is not here
    does not exist for this app.
    """

    name: str = Field(description="The engine's own name for the field, used in queries.")
    label: str = Field(description="Human-readable name shown on the Filters page.")
    type: FieldType = Field(description="Decides which comparisons are allowed.")
    unit: str | None = Field(
        default=None,
        description="Unit shown beside the reading, e.g. '%' or 'x' or 'USD'. None when unitless.",
    )
    choices: list[str] | None = Field(
        default=None,
        description="The allowed values, when the engine enumerates them. None when free-valued.",
    )


class Rule(BaseModel):
    """One filter rule: a field, a comparison, and one or two values.

    Rules combine with AND only. Grouped OR conditions are out of scope for
    this build: the evidence shown under each shortlist row is a flat list of
    readings, and a nested condition has no honest way to render there.
    """

    id: int | None = Field(default=None, description="Store id. Absent when proposing a new rule.")
    field: str = Field(description="Must name a field in the active engine's catalog.")
    comparison: Comparison
    value: Any = Field(
        description=(
            "The threshold, or the low edge of a two-valued comparison. When "
            "value_is_field is true this is the NAME of another catalog field to "
            "compare against instead of a number."
        )
    )
    value2: Any | None = Field(
        default=None, description="The high edge. Required for 'between'/'not_between', else null."
    )
    value_is_field: bool = Field(
        default=False,
        description=(
            "Compare this field against another FIELD rather than a fixed number - "
            "'price above its own 200-day average' is that shape, and there is no "
            "ready-made ratio field to use instead."
        ),
    )
    label: str = Field(default="", description="What this rule means, in plain English.")
    active: bool = Field(default=True, description="Inactive rules are kept but not scanned on.")
    position: int = Field(default=0, description="Display order.")

    @model_validator(mode="after")
    def _shape_is_consistent(self) -> "Rule":
        """Structural checks only.

        Whether the FIELD exists and whether its TYPE allows this comparison
        can only be answered against a live catalog, so that check lives in
        `filters.validate_rule` where the catalog is in hand.
        """
        if self.value_is_field:
            if not isinstance(self.value, str) or not self.value:
                raise ValueError("value_is_field needs value to name a field")
            if self.comparison in TWO_VALUED or self.comparison in LIST_VALUED:
                raise ValueError(
                    f"{self.comparison.value} cannot compare against another field"
                )
            return self
        if self.comparison in TWO_VALUED:
            if self.value2 is None:
                raise ValueError(f"{self.comparison.value} needs a high edge (value2)")
            try:
                if float(self.value) >= float(self.value2):
                    raise ValueError(
                        f"low edge {self.value} must be below high edge {self.value2}"
                    )
            except (TypeError, ValueError) as exc:
                if "low edge" in str(exc):
                    raise
                raise ValueError(f"{self.comparison.value} needs two numbers") from exc
        elif self.comparison in LIST_VALUED:
            if not isinstance(self.value, list) or not self.value:
                raise ValueError(f"{self.comparison.value} needs a non-empty list of values")
        elif self.value2 is not None:
            raise ValueError(f"{self.comparison.value} takes one value; value2 must be null")
        return self


class Reading(BaseModel):
    """One rule's measurement of one symbol, captured at scan time.

    Captured rather than recomputed on demand, because tomorrow the data will
    say something else and a run has to stay readable.
    """

    field: str
    label: str
    comparison: Comparison
    value: Any = Field(description="What the symbol actually read.")
    threshold: Any = Field(description="What it was measured against.")
    threshold_field: str | None = Field(
        default=None,
        description="The field the threshold came from, when the rule compares field to field.",
    )
    threshold_high: Any | None = Field(
        default=None, description="The high edge, for a two-valued comparison."
    )
    unit: str | None = None
    passed: bool
    margin: float = Field(
        description="How far past the threshold, normalised. This rule's contribution to the score."
    )


class ShortlistEntry(BaseModel):
    """One candidate on a run's shortlist.

    A candidate for the reader's own research. Never a recommendation.
    """

    rank: int
    ticker: str
    name: str = ""
    score: float = Field(description="Sum of the normalised margins across every active rule.")
    readings: list[Reading] = Field(description="Every active rule's reading, with its threshold.")


class RunStatus(str, Enum):
    """How a scan ended.

    `partial` exists because a shortlist drawn from the fraction of a universe
    that happened to answer looks exactly like a good one.
    """

    RUNNING = "running"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class DeliveryStatus(str, Enum):
    """Where the morning email got to.

    `ATTEMPTED` is written BEFORE the send and is the state a crash leaves
    behind. It exists so a restart finds evidence the attempt happened rather
    than sending again — a doubled morning email is this app's most visible
    possible bug.
    """

    NOT_ATTEMPTED = "not_attempted"
    ATTEMPTED = "attempted"
    SENT = "sent"
    FAILED = "failed"


class Delivery(BaseModel):
    """The email outcome for one run."""

    status: DeliveryStatus = DeliveryStatus.NOT_ATTEMPTED
    attempted_at: datetime | None = None
    sent_at: datetime | None = None
    recipient: str = Field(
        default="", description="Partially masked. The full address is never logged or shown."
    )
    reason: str = Field(
        default="",
        description="The mail server's own answer when a send failed. Kept verbatim.",
    )


class SettingsSnapshot(BaseModel):
    """What the scan read at start.

    Recorded on the run so a mid-scan or later edit can never make history
    read wrong: a run can always say exactly which rules produced it.
    """

    engine: str
    universe_name: str
    universe_size: int = Field(description="0 for the unrestricted Market universe.")
    shortlist_size: int
    rules: list[Rule]


class Run(BaseModel):
    """One scan."""

    id: int
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None

    engine: str = Field(description="Which engine ran: 'library' or 'local'.")
    library_version: str = Field(description="The pinned version of the data library it used.")

    universe_name: str
    universe_size: int = Field(description="Symbols the universe holds. 0 means unrestricted.")
    scanned: int = Field(description="Symbols the scan actually got data for.")
    skipped: int = Field(description="Symbols that failed to load and were counted, not dropped.")
    skip_reasons: dict[str, int] = Field(
        default_factory=dict, description="Skip reason to count, in aggregate."
    )

    status: RunStatus
    reason: str = Field(default="", description="Why it failed, or why it is partial. Empty when clean.")

    settings_snapshot: SettingsSnapshot
    shortlist: list[ShortlistEntry] = Field(default_factory=list)
    delivery: Delivery = Field(
        default_factory=lambda: Delivery(),
        description="Whether the morning email for this run was sent, and what happened.",
    )


class RunSummary(BaseModel):
    """A run without its shortlist, for the history list."""

    id: int
    started_at: datetime
    duration_ms: int | None
    engine: str
    universe_name: str
    scanned: int
    skipped: int
    status: RunStatus
    reason: str
    shortlist_count: int
    delivery_status: DeliveryStatus = DeliveryStatus.NOT_ATTEMPTED


class Universe(BaseModel):
    """A named symbol list, or the unrestricted whole market."""

    id: int
    name: str
    is_market: bool = Field(
        description="True for the one universe that applies no symbol restriction at all."
    )
    is_active: bool
    symbol_count: int
    source: str = Field(default="", description="Where the seeded list came from, and when.")
    symbols: list[str] = Field(default_factory=list)


class SettingChange(BaseModel):
    """One recorded settings change.

    Kept because "why did this morning's shortlist look different" has to be
    answerable from the record, and a console log line is not a record.
    """

    id: int
    changed_at: datetime
    subject: str = Field(description="Which page the change came from.")
    what: str
    old_value: str = ""
    new_value: str = ""


class AppSettings(BaseModel):
    """The editable settings, as the pages see them. Secrets are never here."""

    scan_engine: str
    active_universe: str
    shortlist_size: int
    email_to: str


class HealthResponse(BaseModel):
    """Is the app up, when did it last scan, and which engine is active."""

    status: str
    engine: str
    scan_in_progress: bool
    last_run_at: datetime | None
    last_run_status: RunStatus | None
    last_run_id: int | None
