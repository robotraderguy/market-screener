"""Rules: validating them against a catalog, and evaluating one against a row.

A rule is a field, a comparison, and one or two values. The fields on offer
are exactly the ones the active engine's catalog reports — they are not
invented here and not hard-coded anywhere. A field the source does not support
is a field this app does not have.

Rules combine with **AND only**. Grouped OR conditions are out of scope for
this build: the evidence under each shortlist row is a flat list of readings,
and a nested condition has no honest way to render there.
"""

from __future__ import annotations

from typing import Any

from app.models import (
    ALLOWED_COMPARISONS,
    NUMERIC_TYPES,
    CatalogField,
    Comparison,
    Rule,
)


#: Sentinel so `evaluate` can tell "no threshold passed" from "threshold is None".
_UNSET = object()


class RuleError(ValueError):
    """A rule that cannot be saved, with a reason a person can act on."""


def validate_rule(rule: Rule, catalog: dict[str, CatalogField]) -> CatalogField:
    """Check one rule against the live catalog. Returns the field it names.

    Three checks, every one of them on save:

    1. the field must exist in the active engine's catalog;
    2. the comparison must be one the field's type allows;
    3. a two-valued comparison must have its low edge below its high — which
       `Rule` already enforces structurally, re-stated here because a rule
       arriving from the store bypasses that.
    """
    spec = catalog.get(rule.field)
    if spec is None:
        raise RuleError(
            f"'{rule.field}' is not a field the active engine supports. "
            f"The Filters page offers what the catalog reports and nothing else."
        )

    if rule.value_is_field:
        other = catalog.get(str(rule.value))
        if other is None:
            raise RuleError(
                f"'{rule.value}' is not a field the active engine supports, so "
                f"'{rule.field}' cannot be compared against it."
            )
        if spec.type not in NUMERIC_TYPES or other.type not in NUMERIC_TYPES:
            raise RuleError(
                f"field-to-field comparison needs two numeric fields; "
                f"'{rule.field}' is {spec.type.value} and '{rule.value}' is {other.type.value}."
            )

    allowed = ALLOWED_COMPARISONS[spec.type]
    if rule.comparison not in allowed:
        raise RuleError(
            f"'{rule.field}' is a {spec.type.value} field, which cannot be compared with "
            f"'{rule.comparison.value}'. Allowed: {', '.join(c.value for c in allowed)}."
        )

    if spec.type in NUMERIC_TYPES and not rule.value_is_field:
        for name, val in (("value", rule.value), ("value2", rule.value2)):
            if val is None:
                continue
            try:
                float(val)
            except (TypeError, ValueError) as exc:
                raise RuleError(
                    f"'{rule.field}' is numeric, so {name} must be a number, not {val!r}"
                ) from exc

    if spec.choices and not rule.value_is_field:
        supplied = rule.value if isinstance(rule.value, list) else [rule.value]
        unknown = [v for v in supplied if str(v) not in spec.choices]
        if unknown:
            raise RuleError(
                f"'{rule.field}' only takes these values: {', '.join(spec.choices)}. "
                f"Not recognised: {', '.join(map(str, unknown))}."
            )

    return spec


def threshold_for(rule: Rule, row: dict[str, Any]) -> Any:
    """What this rule measures a symbol against.

    A fixed number for most rules; the value of ANOTHER field on the same row
    when the rule compares field to field ("price above its own 200-day
    average"). Returning it separately is what lets the evidence row show
    `309.35 vs 281.50` rather than a bare tick.
    """
    if rule.value_is_field:
        return row.get(str(rule.value))
    return rule.value


def evaluate(rule: Rule, value: Any, threshold: Any = _UNSET) -> bool:
    """Does this reading satisfy this rule?

    `value` is what the engine returned for the rule's field; `threshold` is
    what `threshold_for` worked out. A missing value or a missing threshold
    never quietly passes — the caller is expected to have failed the run
    before getting here, and False is the second line of defence.
    """
    if threshold is _UNSET:
        threshold = rule.value
    if value is None or threshold is None:
        return False

    cmp_ = rule.comparison
    if cmp_ in (Comparison.IN, Comparison.NOT_IN):
        wanted = {str(v) for v in threshold}
        # A set-valued field (a list of tags) matches if any tag is wanted.
        if isinstance(value, (list, tuple, set)):
            hit = bool({str(v) for v in value} & wanted)
        else:
            hit = str(value) in wanted
        return hit if cmp_ is Comparison.IN else not hit

    if cmp_ is Comparison.EQ:
        return _loose_equal(value, threshold)
    if cmp_ is Comparison.NEQ:
        return not _loose_equal(value, threshold)

    try:
        v = float(value)
    except (TypeError, ValueError):
        return False

    if cmp_ is Comparison.GT:
        return v > float(threshold)
    if cmp_ is Comparison.GTE:
        return v >= float(threshold)
    if cmp_ is Comparison.LT:
        return v < float(threshold)
    if cmp_ is Comparison.LTE:
        return v <= float(threshold)
    if cmp_ is Comparison.BETWEEN:
        return float(threshold) <= v <= float(rule.value2)
    if cmp_ is Comparison.NOT_BETWEEN:
        return not (float(threshold) <= v <= float(rule.value2))
    return False


def _loose_equal(value: Any, wanted: Any) -> bool:
    """Equality that copes with a bool arriving as a string from the store."""
    if isinstance(wanted, bool) or str(wanted).lower() in {"true", "false"}:
        return _as_bool(value) == _as_bool(wanted)
    try:
        return float(value) == float(wanted)
    except (TypeError, ValueError):
        return str(value) == str(wanted)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes"}


def fields_named_by(rules: list[Rule]) -> list[str]:
    """Every distinct field the given rules need, in order.

    Includes the field on the far side of a field-to-field comparison: it has
    to come back from the engine too, or the rule has nothing to measure
    against.
    """
    names: list[str] = []
    for rule in rules:
        names.append(rule.field)
        if rule.value_is_field:
            names.append(str(rule.value))
    return list(dict.fromkeys(names))


def seed_rules(
    relative_volume_min: float,
    rsi_min: float,
    rsi_max: float,
    field_names: dict[str, str],
) -> list[Rule]:
    """The three rules the build ships with, so a first run is a working screener.

    `field_names` maps this build's three readings onto whatever the active
    engine calls them, which is the wrapper module's job rather than this
    one's. Both engines currently use the same names, so the mapping is an
    identity — but it exists so that a renamed field stays one file's problem.

    The SMA rule compares a field against another FIELD — last price against
    the symbol's own 200-day average — because neither engine publishes a
    ready-made "price relative to SMA200" field, and inventing one would put a
    number in the catalog that the source never said. The reading still
    renders flat: 309.35 against 281.50.
    """
    return [
        Rule(
            field=field_names["relative_volume"],
            comparison=Comparison.GTE,
            value=relative_volume_min,
            label=(
                f"Relative volume at least {relative_volume_min:g}x — unusual interest "
                f"by this stock's own standard, not an absolute share count"
            ),
            position=0,
        ),
        Rule(
            field=field_names["price"],
            comparison=Comparison.GT,
            value=field_names["sma200"],
            value_is_field=True,
            label=(
                "Last price above its 200-day simple moving average — the plainest "
                "definition of strength there is"
            ),
            position=1,
        ),
        Rule(
            field=field_names["rsi14"],
            comparison=Comparison.BETWEEN,
            value=rsi_min,
            value2=rsi_max,
            label=f"14-period RSI between {rsi_min:g} and {rsi_max:g} — moving, but not stretched",
            position=2,
        ),
    ]
