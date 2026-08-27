"""The score, and the evidence behind it.

**This is the one place the composite score is defined.** A symbol must
satisfy EVERY active rule to be a candidate; candidates are then ranked by how
far past each threshold they sit, normalised per rule so that a relative-volume
rule and an RSI rule contribute on the same scale, and summed.

No machine learning, no external signal, no forecasting. The method is
arithmetic on the values the engine returned, on purpose — a reader can check
it by hand, which is the only reason to trust a list nobody watched get made.

What comes out is a list of **candidates for the reader's own research**. It is
never advice.
"""

from __future__ import annotations

import logging
from typing import Any

from app.filters import evaluate, threshold_for
from app.models import CatalogField, Comparison, Reading, Rule

log = logging.getLogger(__name__)

#: Keeps a threshold of zero from dividing by nothing. A rule whose threshold
#: is 0 is measured against the reading's own size instead.
_EPS = 1e-9


def _margin(rule: Rule, value: Any, threshold: Any) -> float:
    """How far past its threshold this reading sits, normalised.

    Normalised so rules on wildly different scales are comparable:

    * one-sided (``>``, ``>=``, ``<``, ``<=``) — the distance past the
      threshold as a FRACTION of the threshold. Relative volume 3.0 against a
      1.5 threshold scores 1.0; price 309 against an average of 281 scores
      0.10.
    * two-sided (``between``) — distance from the nearest edge as a fraction
      of the half-width. Dead centre of the band scores 1.0, right on an edge
      scores 0. RSI 60 in a 50–70 band scores 1.0.
    * categorical (``eq``, ``in``, and friends) — 0. There is no "further
      past" a category, so such a rule gates candidacy without moving the
      ranking, and saying that plainly beats inventing a number for it.

    Never negative: a reading below its threshold has already failed the rule
    and cannot be on the shortlist at all.
    """
    cmp_ = rule.comparison
    try:
        if cmp_ in (Comparison.GT, Comparison.GTE):
            t = float(threshold)
            return max(0.0, (float(value) - t) / max(abs(t), _EPS))
        if cmp_ in (Comparison.LT, Comparison.LTE):
            t = float(threshold)
            return max(0.0, (t - float(value)) / max(abs(t), _EPS))
        if cmp_ is Comparison.BETWEEN:
            lo, hi = float(threshold), float(rule.value2)
            half = (hi - lo) / 2
            if half <= 0:
                return 0.0
            v = float(value)
            return max(0.0, min(v - lo, hi - v) / half)
        if cmp_ is Comparison.NOT_BETWEEN:
            lo, hi = float(threshold), float(rule.value2)
            half = max((hi - lo) / 2, _EPS)
            v = float(value)
            return max(0.0, max(lo - v, v - hi) / half)
    except (TypeError, ValueError):
        # Only reachable if a value slipped past the populated-field check.
        # Scoring it 0 rather than guessing keeps a bad reading from lifting a
        # symbol up the list.
        log.warning(
            "could not measure rule %s %s against value %r; scoring 0",
            rule.field,
            cmp_.value,
            value,
        )
        return 0.0
    return 0.0


def read(
    rule: Rule,
    row: dict[str, Any],
    catalog: dict[str, CatalogField],
) -> Reading:
    """Measure one symbol against one rule, capturing what it read.

    Captured at scan time rather than recomputed later, because tomorrow the
    data will say something else and a run has to keep meaning what it meant.
    """
    value = row.get(rule.field)
    threshold = threshold_for(rule, row)
    spec = catalog.get(rule.field)
    passed = evaluate(rule, value, threshold)
    return Reading(
        field=rule.field,
        label=rule.label or rule.field,
        comparison=rule.comparison,
        value=value,
        threshold=threshold,
        threshold_field=str(rule.value) if rule.value_is_field else None,
        threshold_high=rule.value2,
        unit=spec.unit if spec else None,
        passed=passed,
        margin=_margin(rule, value, threshold) if passed else 0.0,
    )


def score_row(
    rules: list[Rule],
    row: dict[str, Any],
    catalog: dict[str, CatalogField],
) -> tuple[bool, float, list[Reading]]:
    """Score one symbol against every active rule.

    Returns (is a candidate, composite score, the evidence). A symbol is a
    candidate only if EVERY rule passed — the readings are still returned when
    it is not, because the caller logs why.
    """
    readings = [read(rule, row, catalog) for rule in rules]
    qualifies = all(r.passed for r in readings)
    return qualifies, round(sum(r.margin for r in readings), 6), readings
