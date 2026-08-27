"""The run store: one SQLite file, and the only module that opens it.

No database server. SQLite ships inside Python as `sqlite3`, the whole thing is
a single file beside the app, and the deploy mounts a volume and points
`DATABASE_PATH` at it. Nothing to install, nothing to host, no credentials.

It holds three things:

* **the runs** — every scan, with its shortlist and the evidence under each row;
* **the editable settings** — the universes, the filter rules, the shortlist
  size and the delivery address, seeded once from `.env` and edited on the
  dashboard's pages afterwards;
* **nothing secret**. The mail credentials and the schedule live in the
  environment and no page can show them or change them.

Every read and write in the app goes through here. Nothing else opens the file.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator

from app.config import SEED_UNIVERSE_DIR, settings
from app.engines import seed_field_names
from app.filters import seed_rules
from app.models import (
    AppSettings,
    Delivery,
    SettingChange,
    DeliveryStatus,
    Reading,
    Rule,
    Run,
    RunStatus,
    RunSummary,
    SettingsSnapshot,
    ShortlistEntry,
    Universe,
)

log = logging.getLogger(__name__)

#: The one universe that applies no symbol restriction at all.
MARKET_UNIVERSE = "Market"

#: Seed lists that ship in the repo, fetched once by
#: `scripts/fetch_seed_universes.py` and committed with their provenance. The
#: app never fetches constituents at scan time.
SEED_FILES = {
    "Default": "default.txt",
    "S&P 500": "sp500.txt",
    "Nasdaq-100": "nasdaq100.txt",
}

_write_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS universes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    is_market  INTEGER NOT NULL DEFAULT 0,
    source     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS universe_symbols (
    universe_id INTEGER NOT NULL REFERENCES universes(id) ON DELETE CASCADE,
    symbol      TEXT NOT NULL,
    PRIMARY KEY (universe_id, symbol)
);

CREATE TABLE IF NOT EXISTS rules (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    field          TEXT NOT NULL,
    comparison     TEXT NOT NULL,
    value          TEXT NOT NULL,
    value2         TEXT,
    value_is_field INTEGER NOT NULL DEFAULT 0,
    label          TEXT NOT NULL DEFAULT '',
    active         INTEGER NOT NULL DEFAULT 1,
    position       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    duration_ms       INTEGER,
    engine            TEXT NOT NULL,
    library_version   TEXT NOT NULL DEFAULT '',
    universe_name     TEXT NOT NULL,
    universe_size     INTEGER NOT NULL DEFAULT 0,
    scanned           INTEGER NOT NULL DEFAULT 0,
    skipped           INTEGER NOT NULL DEFAULT 0,
    skip_reasons      TEXT NOT NULL DEFAULT '{}',
    status            TEXT NOT NULL,
    reason            TEXT NOT NULL DEFAULT '',
    settings_snapshot TEXT NOT NULL DEFAULT '{}',
    -- Delivery accounting. `delivery_attempted_at` is written BEFORE the send
    -- so a crash mid-send leaves evidence the attempt happened, rather than a
    -- run that looks unsent and gets mailed twice.
    delivery_status       TEXT NOT NULL DEFAULT 'not_attempted',
    delivery_attempted_at TEXT,
    delivery_sent_at      TEXT,
    delivery_recipient    TEXT NOT NULL DEFAULT '',
    delivery_reason       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS shortlist (
    run_id   INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    rank     INTEGER NOT NULL,
    ticker   TEXT NOT NULL,
    name     TEXT NOT NULL DEFAULT '',
    score    REAL NOT NULL,
    readings TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, rank)
);

CREATE TABLE IF NOT EXISTS run_skips (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (run_id, symbol)
);

-- Every settings change, so "why did this morning's shortlist look different"
-- is answerable from the record rather than from memory. A log line in the
-- host's console is not a record: it scrolls away, and on a cloud host it is
-- gone entirely by the time anyone asks.
CREATE TABLE IF NOT EXISTS settings_changes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    changed_at TEXT NOT NULL,
    subject    TEXT NOT NULL,
    what       TEXT NOT NULL,
    old_value  TEXT NOT NULL DEFAULT '',
    new_value  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_changes_at ON settings_changes(changed_at DESC);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def connect() -> Generator[sqlite3.Connection]:
    """Open the one file. Every caller in the app comes through here."""
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        # WAL so a long scan writing its run cannot block the dashboard reading
        # the previous one.
        conn.execute("PRAGMA journal_mode = WAL")
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------- schema ----


def initialise() -> None:
    """Create the schema and seed it, once. Safe to call on every start."""
    with _write_lock, connect() as conn:
        conn.executescript(SCHEMA)
        _add_missing_columns(conn)
        _seed_settings(conn)
        _seed_universes(conn)
        _seed_rules(conn)
    log.info("run store ready at %s", settings.database_path)


#: Columns added after the first version of the schema shipped. `CREATE TABLE
#: IF NOT EXISTS` will not add a column to a table that already exists, so a
#: store created before delivery accounting would fail on every query that
#: names one - loudly, but for a reason nobody would guess quickly.
_ADDED_COLUMNS = {
    "runs": {
        "delivery_status": "TEXT NOT NULL DEFAULT 'not_attempted'",
        "delivery_attempted_at": "TEXT",
        "delivery_sent_at": "TEXT",
        "delivery_recipient": "TEXT NOT NULL DEFAULT ''",
        "delivery_reason": "TEXT NOT NULL DEFAULT ''",
    },
}


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Bring an older store up to the current schema."""
    for table, columns in _ADDED_COLUMNS.items():
        present = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns.items():
            if name not in present:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                log.info("store upgraded: added %s.%s", table, name)


def _seed_settings(conn: sqlite3.Connection) -> None:
    """Copy the `.env` seeds in, the first time and never again.

    After this the store wins. Changing a seed in `.env` later does nothing,
    which is what the file itself says it does.
    """
    seeds = {
        "scan_engine": settings.scan_engine,
        "active_universe": settings.active_universe,
        "shortlist_size": settings.shortlist_size,
        "email_to": settings.email_to,
    }
    for key, value in seeds.items():
        row = conn.execute("SELECT 1 FROM app_settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?)",
                (key, json.dumps(value)),
            )
            log.info("seeded setting %s = %r from the environment", key, value)


def _seed_universes(conn: sqlite3.Connection) -> None:
    """Create the Market universe and load the committed seed files.

    The seed files are only ever a first-run default. After this the store is
    what the scan reads and the Universe page is what edits it, so an edit
    survives and re-running this changes nothing.
    """
    existing = {r["name"] for r in conn.execute("SELECT name FROM universes")}

    if MARKET_UNIVERSE not in existing:
        conn.execute(
            "INSERT INTO universes (name, is_market, source, created_at) VALUES (?, 1, ?, ?)",
            (
                MARKET_UNIVERSE,
                "No symbol restriction. Only the library engine can scan this.",
                _now().isoformat(),
            ),
        )
        log.info("seeded the %s universe", MARKET_UNIVERSE)

    for name, filename in SEED_FILES.items():
        if name in existing:
            continue
        path = SEED_UNIVERSE_DIR / filename
        if not path.exists():
            # Loud, because the alternative is a universe that silently is not
            # there. The seed files are produced by
            # scripts/fetch_seed_universes.py and committed.
            log.error(
                "seed universe %r is missing its file %s - the universe was NOT created. "
                "Run scripts/fetch_seed_universes.py to fetch it.",
                name,
                path,
            )
            continue
        symbols, source = _read_seed_file(path)
        if not symbols:
            log.error("seed file %s holds no symbols - universe %r NOT created", path, name)
            continue
        cursor = conn.execute(
            "INSERT INTO universes (name, is_market, source, created_at) VALUES (?, 0, ?, ?)",
            (name, source, _now().isoformat()),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO universe_symbols (universe_id, symbol) VALUES (?, ?)",
            [(cursor.lastrowid, s) for s in symbols],
        )
        log.info("seeded universe %r with %d symbols from %s", name, len(symbols), path.name)


def _read_seed_file(path: Path) -> tuple[list[str], str]:
    """Read a committed seed list and its provenance header."""
    symbols: list[str] = []
    source_lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            source_lines.append(stripped.lstrip("# ").strip())
            continue
        symbols.append(stripped.upper())
    return symbols, " | ".join(source_lines)


def _seed_rules(conn: sqlite3.Connection) -> None:
    """Install the three shipped rules, so a first run is a working screener."""
    count = conn.execute("SELECT COUNT(*) AS n FROM rules").fetchone()["n"]
    if count:
        return
    _write_rules(conn, _default_rules())
    log.info("seeded the three default filter rules")


def _default_rules() -> list[Rule]:
    """The three the build ships with, named for the ACTIVE engine's catalog."""
    engine_name = _read_setting_raw("scan_engine", settings.scan_engine)
    return seed_rules(
        relative_volume_min=settings.filter_relative_volume_min,
        rsi_min=settings.filter_rsi_min,
        rsi_max=settings.filter_rsi_max,
        field_names=seed_field_names(engine_name),
    )


def _read_setting_raw(key: str, fallback: Any) -> Any:
    """Read one setting without recursing through `initialise`."""
    try:
        with connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
            return json.loads(row["value"]) if row else fallback
    except sqlite3.Error:
        return fallback


def _write_rules(conn: sqlite3.Connection, rules: list[Rule]) -> None:
    conn.execute("DELETE FROM rules")
    conn.executemany(
        "INSERT INTO rules (field, comparison, value, value2, value_is_field, label, "
        "active, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                r.field,
                r.comparison.value,
                json.dumps(r.value),
                json.dumps(r.value2) if r.value2 is not None else None,
                int(r.value_is_field),
                r.label,
                int(r.active),
                i,
            )
            for i, r in enumerate(rules)
        ],
    )


# -------------------------------------------------------------- settings ----


def get_settings() -> AppSettings:
    """The editable settings, as the pages see them. Never any secret."""
    with connect() as conn:
        rows = {r["key"]: json.loads(r["value"]) for r in conn.execute(
            "SELECT key, value FROM app_settings"
        )}
    return AppSettings(
        scan_engine=rows.get("scan_engine", settings.scan_engine),
        active_universe=rows.get("active_universe", settings.active_universe),
        shortlist_size=int(rows.get("shortlist_size", settings.shortlist_size)),
        email_to=rows.get("email_to", settings.email_to),
    )


def update_settings(**changes: Any) -> AppSettings:
    """Change one or more editable settings."""
    with _write_lock, connect() as conn:
        for key, value in changes.items():
            if value is None:
                continue
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )
            log.info("setting %s changed to %r", key, value)
    return get_settings()


def record_change(subject: str, what: str, old: object = "", new: object = "") -> None:
    """Write one settings change to the record.

    `subject` is which page it came from - Settings, Filters, Universe - so the
    record reads as a story rather than a pile of key-value pairs.
    """
    with _write_lock, connect() as conn:
        conn.execute(
            "INSERT INTO settings_changes (changed_at, subject, what, old_value, new_value) "
            "VALUES (?, ?, ?, ?, ?)",
            (_now().isoformat(), subject, what, str(old), str(new)),
        )
    log.info("%s: %s (%r -> %r)", subject, what, old, new)


def recent_changes(limit: int = 25) -> list[SettingChange]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM settings_changes ORDER BY changed_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        SettingChange(
            id=r["id"],
            changed_at=datetime.fromisoformat(r["changed_at"]),
            subject=r["subject"],
            what=r["what"],
            old_value=r["old_value"],
            new_value=r["new_value"],
        )
        for r in rows
    ]


# ------------------------------------------------------------- universes ----


def list_universes(include_symbols: bool = False) -> list[Universe]:
    active = get_settings().active_universe
    with connect() as conn:
        rows = conn.execute(
            "SELECT u.id, u.name, u.is_market, u.source, "
            "  (SELECT COUNT(*) FROM universe_symbols s WHERE s.universe_id = u.id) AS n "
            "FROM universes u ORDER BY u.is_market DESC, u.name"
        ).fetchall()
        out = []
        for r in rows:
            symbols = []
            if include_symbols:
                symbols = [
                    s["symbol"]
                    for s in conn.execute(
                        "SELECT symbol FROM universe_symbols WHERE universe_id = ? "
                        "ORDER BY symbol",
                        (r["id"],),
                    )
                ]
            out.append(
                Universe(
                    id=r["id"],
                    name=r["name"],
                    is_market=bool(r["is_market"]),
                    is_active=r["name"] == active,
                    symbol_count=r["n"],
                    source=r["source"],
                    symbols=symbols,
                )
            )
    return out


def get_universe(name: str) -> Universe | None:
    for u in list_universes(include_symbols=True):
        if u.name == name:
            return u
    return None


def create_universe(name: str, symbols: list[str], source: str = "") -> Universe:
    clean = _clean_symbols(symbols)
    with _write_lock, connect() as conn:
        cursor = conn.execute(
            "INSERT INTO universes (name, is_market, source, created_at) VALUES (?, 0, ?, ?)",
            (name, source, _now().isoformat()),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO universe_symbols (universe_id, symbol) VALUES (?, ?)",
            [(cursor.lastrowid, s) for s in clean],
        )
    log.info("universe %r created with %d symbols", name, len(clean))
    return get_universe(name)  # type: ignore[return-value]


def set_universe_symbols(name: str, symbols: list[str]) -> Universe:
    """Replace a universe's symbol list wholesale (the bulk-paste path)."""
    clean = _clean_symbols(symbols)
    with _write_lock, connect() as conn:
        row = conn.execute("SELECT id, is_market FROM universes WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise KeyError(name)
        if row["is_market"]:
            raise ValueError(f"{MARKET_UNIVERSE} applies no symbol restriction and holds no list")
        if not clean and name == get_settings().active_universe:
            # A screener with nothing to scan is a misconfiguration, not a
            # choice. Market is exempt above: it restricts nothing by design
            # and is not a symbol list to empty.
            raise ValueError(
                "this is the ACTIVE universe and it cannot be left empty - "
                "switch the active universe first, or keep at least one symbol"
            )
        conn.execute("DELETE FROM universe_symbols WHERE universe_id = ?", (row["id"],))
        conn.executemany(
            "INSERT OR IGNORE INTO universe_symbols (universe_id, symbol) VALUES (?, ?)",
            [(row["id"], s) for s in clean],
        )
    log.info("universe %r now holds %d symbols", name, len(clean))
    return get_universe(name)  # type: ignore[return-value]


def rename_universe(name: str, new_name: str) -> Universe:
    with _write_lock, connect() as conn:
        row = conn.execute("SELECT id, is_market FROM universes WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise KeyError(name)
        if row["is_market"]:
            raise ValueError(f"{MARKET_UNIVERSE} cannot be renamed")
        conn.execute("UPDATE universes SET name = ? WHERE id = ?", (new_name, row["id"]))
    if get_settings().active_universe == name:
        update_settings(active_universe=new_name)
    log.info("universe %r renamed to %r", name, new_name)
    return get_universe(new_name)  # type: ignore[return-value]


def delete_universe(name: str) -> None:
    with _write_lock, connect() as conn:
        row = conn.execute("SELECT id, is_market FROM universes WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise KeyError(name)
        if row["is_market"]:
            raise ValueError(f"{MARKET_UNIVERSE} cannot be deleted")
        if get_settings().active_universe == name:
            raise ValueError("the active universe cannot be deleted - switch to another first")
        remaining = conn.execute("SELECT COUNT(*) AS n FROM universes").fetchone()["n"]
        if remaining <= 1:
            raise ValueError("this is the last universe - a screener needs something to scan")
        conn.execute("DELETE FROM universes WHERE id = ?", (row["id"],))
    log.info("universe %r deleted", name)


def _clean_symbols(symbols: list[str]) -> list[str]:
    """Uppercase, de-duplicate, drop blanks. Order preserved."""
    out: list[str] = []
    for s in symbols:
        token = str(s).strip().upper()
        if token and token not in out:
            out.append(token)
    return out


# ----------------------------------------------------------------- rules ----


def list_rules(active_only: bool = False) -> list[Rule]:
    sql = "SELECT * FROM rules"
    if active_only:
        sql += " WHERE active = 1"
    sql += " ORDER BY position, id"
    with connect() as conn:
        return [_row_to_rule(r) for r in conn.execute(sql)]


def _row_to_rule(row: sqlite3.Row) -> Rule:
    return Rule(
        id=row["id"],
        field=row["field"],
        comparison=row["comparison"],
        value=json.loads(row["value"]),
        value2=json.loads(row["value2"]) if row["value2"] is not None else None,
        value_is_field=bool(row["value_is_field"]),
        label=row["label"],
        active=bool(row["active"]),
        position=row["position"],
    )


def add_rule(rule: Rule) -> Rule:
    with _write_lock, connect() as conn:
        position = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS p FROM rules"
        ).fetchone()["p"]
        cursor = conn.execute(
            "INSERT INTO rules (field, comparison, value, value2, value_is_field, label, "
            "active, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rule.field,
                rule.comparison.value,
                json.dumps(rule.value),
                json.dumps(rule.value2) if rule.value2 is not None else None,
                int(rule.value_is_field),
                rule.label,
                int(rule.active),
                position,
            ),
        )
        row = conn.execute("SELECT * FROM rules WHERE id = ?", (cursor.lastrowid,)).fetchone()
    log.info("rule added: %s %s %r", rule.field, rule.comparison.value, rule.value)
    return _row_to_rule(row)


def update_rule(rule_id: int, rule: Rule) -> Rule:
    with _write_lock, connect() as conn:
        found = conn.execute("SELECT 1 FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if found is None:
            raise KeyError(rule_id)
        conn.execute(
            "UPDATE rules SET field = ?, comparison = ?, value = ?, value2 = ?, "
            "value_is_field = ?, label = ?, active = ? WHERE id = ?",
            (
                rule.field,
                rule.comparison.value,
                json.dumps(rule.value),
                json.dumps(rule.value2) if rule.value2 is not None else None,
                int(rule.value_is_field),
                rule.label,
                int(rule.active),
                rule_id,
            ),
        )
        row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
    log.info("rule %d changed to %s %s %r", rule_id, rule.field, rule.comparison.value, rule.value)
    return _row_to_rule(row)


def delete_rule(rule_id: int) -> None:
    with _write_lock, connect() as conn:
        cursor = conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        if cursor.rowcount == 0:
            raise KeyError(rule_id)
    log.info("rule %d deleted", rule_id)


def restore_default_rules() -> list[Rule]:
    """Put the three shipped rules back, in one click."""
    with _write_lock, connect() as conn:
        _write_rules(conn, _default_rules())
    log.info("filter rules restored to the three defaults")
    return list_rules()


# ------------------------------------------------------------------ runs ----


def start_run(snapshot: SettingsSnapshot, engine: str, library_version: str) -> int:
    """Open a run row before the scan does anything.

    Written first, on purpose: a morning with NO row is indistinguishable from
    a morning where the schedule never fired, and that distinction is the first
    thing anyone debugging this will need.
    """
    with _write_lock, connect() as conn:
        cursor = conn.execute(
            "INSERT INTO runs (started_at, engine, library_version, universe_name, "
            "universe_size, status, settings_snapshot) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                _now().isoformat(),
                engine,
                library_version,
                snapshot.universe_name,
                snapshot.universe_size,
                RunStatus.RUNNING.value,
                snapshot.model_dump_json(),
            ),
        )
    log.info("run %d opened (engine=%s, universe=%s)", cursor.lastrowid, engine, snapshot.universe_name)
    return int(cursor.lastrowid)


def finish_run(
    run_id: int,
    status: RunStatus,
    reason: str,
    scanned: int,
    skipped: dict[str, str],
    shortlist: list[ShortlistEntry],
) -> None:
    """Close a run and write everything it produced.

    Called on EVERY path, including failure and an empty shortlist. An empty
    shortlist is a normal result: some mornings nothing satisfies every rule.
    """
    reasons: dict[str, int] = {}
    for why in skipped.values():
        # Aggregate on the reason's opening clause so a hundred variations of
        # the same vendor error read as one line rather than a hundred.
        key = why.split(":")[0].strip() or "unknown"
        reasons[key] = reasons.get(key, 0) + 1

    with _write_lock, connect() as conn:
        started = conn.execute(
            "SELECT started_at FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        if started is None:
            raise KeyError(run_id)
        finished = _now()
        duration = int(
            (finished - datetime.fromisoformat(started["started_at"])).total_seconds() * 1000
        )
        conn.execute(
            "UPDATE runs SET finished_at = ?, duration_ms = ?, scanned = ?, skipped = ?, "
            "skip_reasons = ?, status = ?, reason = ? WHERE id = ?",
            (
                finished.isoformat(),
                duration,
                scanned,
                len(skipped),
                json.dumps(reasons),
                status.value,
                reason,
                run_id,
            ),
        )
        conn.execute("DELETE FROM shortlist WHERE run_id = ?", (run_id,))
        conn.executemany(
            "INSERT INTO shortlist (run_id, rank, ticker, name, score, readings) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    run_id,
                    e.rank,
                    e.ticker,
                    e.name,
                    e.score,
                    json.dumps([r.model_dump(mode="json") for r in e.readings]),
                )
                for e in shortlist
            ],
        )
        conn.execute("DELETE FROM run_skips WHERE run_id = ?", (run_id,))
        conn.executemany(
            "INSERT INTO run_skips (run_id, symbol, reason) VALUES (?, ?, ?)",
            [(run_id, sym, why) for sym, why in skipped.items()],
        )
    log.info(
        "run %d closed: %s (%d scanned, %d skipped, %d on the shortlist, %d ms)%s",
        run_id,
        status.value,
        scanned,
        len(skipped),
        len(shortlist),
        duration,
        f" - {reason}" if reason else "",
    )


def get_run(run_id: int) -> Run | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        return _row_to_run(conn, row)


def get_latest_run() -> Run | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC, id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return _row_to_run(conn, row)


def get_run_on_date(day: str) -> Run | None:
    """The latest run started on a given calendar day, `YYYY-MM-DD` in UTC."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM runs WHERE substr(started_at, 1, 10) = ? "
            "ORDER BY started_at DESC, id DESC LIMIT 1",
            (day,),
        ).fetchone()
        if row is None:
            return None
        return _row_to_run(conn, row)


def list_runs(limit: int = 50, offset: int = 0) -> list[RunSummary]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT r.*, (SELECT COUNT(*) FROM shortlist s WHERE s.run_id = r.id) AS n "
            "FROM runs r ORDER BY r.started_at DESC, r.id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return [
        RunSummary(
            id=r["id"],
            started_at=datetime.fromisoformat(r["started_at"]),
            duration_ms=r["duration_ms"],
            engine=r["engine"],
            universe_name=r["universe_name"],
            scanned=r["scanned"],
            skipped=r["skipped"],
            status=RunStatus(r["status"]),
            reason=r["reason"],
            shortlist_count=r["n"],
            delivery_status=DeliveryStatus(r["delivery_status"]),
        )
        for r in rows
    ]


def get_run_skips(run_id: int) -> dict[str, str]:
    """Which symbols a run skipped, and why. The Universe page shows these."""
    with connect() as conn:
        return {
            r["symbol"]: r["reason"]
            for r in conn.execute(
                "SELECT symbol, reason FROM run_skips WHERE run_id = ? ORDER BY symbol",
                (run_id,),
            )
        }


# -------------------------------------------------------------- delivery ----


def mark_delivery_attempted(run_id: int, recipient: str) -> None:
    """Record the attempt BEFORE the send goes out.

    This is the whole mechanism that stops a doubled morning email: if the
    process dies between here and the mail server's answer, the run is left
    marked `attempted`, which `deliver_run` refuses to send over.
    """
    with _write_lock, connect() as conn:
        cursor = conn.execute(
            "UPDATE runs SET delivery_status = ?, delivery_attempted_at = ?, "
            "delivery_recipient = ?, delivery_reason = '' WHERE id = ?",
            (DeliveryStatus.ATTEMPTED.value, _now().isoformat(), recipient, run_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(run_id)
    log.info("run %d: delivery attempt recorded for %s", run_id, recipient)


def mark_delivery_result(run_id: int, sent: bool, reason: str = "") -> None:
    """Record what the mail server actually said."""
    with _write_lock, connect() as conn:
        conn.execute(
            "UPDATE runs SET delivery_status = ?, delivery_sent_at = ?, delivery_reason = ? "
            "WHERE id = ?",
            (
                DeliveryStatus.SENT.value if sent else DeliveryStatus.FAILED.value,
                _now().isoformat() if sent else None,
                reason,
                run_id,
            ),
        )
    if sent:
        log.info("run %d: email sent", run_id)
    else:
        log.error("run %d: email FAILED - %s", run_id, reason)


def get_delivery(run_id: int) -> Delivery | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    return _row_to_delivery(row) if row else None


def _row_to_delivery(row: sqlite3.Row) -> Delivery:
    return Delivery(
        status=DeliveryStatus(row["delivery_status"]),
        attempted_at=(
            datetime.fromisoformat(row["delivery_attempted_at"])
            if row["delivery_attempted_at"]
            else None
        ),
        sent_at=(
            datetime.fromisoformat(row["delivery_sent_at"]) if row["delivery_sent_at"] else None
        ),
        recipient=row["delivery_recipient"],
        reason=row["delivery_reason"],
    )


def _row_to_run(conn: sqlite3.Connection, row: sqlite3.Row) -> Run:
    entries = [
        ShortlistEntry(
            rank=s["rank"],
            ticker=s["ticker"],
            name=s["name"],
            score=s["score"],
            readings=[Reading(**r) for r in json.loads(s["readings"])],
        )
        for s in conn.execute(
            "SELECT * FROM shortlist WHERE run_id = ? ORDER BY rank", (row["id"],)
        )
    ]
    return Run(
        id=row["id"],
        started_at=datetime.fromisoformat(row["started_at"]),
        finished_at=datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else None,
        duration_ms=row["duration_ms"],
        engine=row["engine"],
        library_version=row["library_version"],
        universe_name=row["universe_name"],
        universe_size=row["universe_size"],
        scanned=row["scanned"],
        skipped=row["skipped"],
        skip_reasons=json.loads(row["skip_reasons"]),
        status=RunStatus(row["status"]),
        reason=row["reason"],
        settings_snapshot=SettingsSnapshot.model_validate_json(row["settings_snapshot"]),
        shortlist=entries,
        delivery=_row_to_delivery(row),
    )
