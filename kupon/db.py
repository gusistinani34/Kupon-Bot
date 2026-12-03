"""SQLite veri katmani.

Kritik kural: kupon olusturuldugunda yazilan oran, olasilik, edge, bahis ve
kupon orani snapshot'lari sonradan degistirilemez. Bunu DB trigger'lari
zorunlu kilar. Sonuc alanlari (status, payout vb.) ise settle tarafindan
guncellenebilir.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Mapping, Sequence

from .markets import ALL_MARKETS
from .utils import round_money

SCHEMA_VERSION = 4

_MARKET_SQL = ",".join(f"'{market}'" for market in ALL_MARKETS)


SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coupons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    coupon_date TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('bot', 'manual')),
    source TEXT NOT NULL DEFAULT 'daily'
        CHECK (source IN ('daily', 'live', 'manual')),
    stake REAL NOT NULL CHECK (stake > 0),
    odds_snapshot REAL NOT NULL CHECK (odds_snapshot >= 1.0),
    bankroll_before REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'won', 'lost', 'void')),
    settled_odds REAL,
    payout REAL,
    settled_at TEXT,
    note TEXT,
    settlement_note TEXT,
    mode TEXT NOT NULL DEFAULT 'dengeli'
);

CREATE TABLE IF NOT EXISTS selections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    coupon_id INTEGER NOT NULL REFERENCES coupons(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    match_date TEXT NOT NULL,
    kickoff_time TEXT,
    league TEXT NOT NULL,
    league_name TEXT,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    market TEXT NOT NULL
        CHECK (market IN ({_MARKET_SQL})),
    odds REAL NOT NULL CHECK (odds >= 1.0),
    odds_source TEXT NOT NULL DEFAULT 'gercek'
        CHECK (odds_source IN ('gercek', 'tahmini', 'manuel')),
    model_prob REAL CHECK (model_prob IS NULL OR (model_prob >= 0 AND model_prob <= 1)),
    edge REAL,
    reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'won', 'lost', 'void')),
    actual_score TEXT,
    settled_at TEXT,
    result_note TEXT
);

CREATE TABLE IF NOT EXISTS bankroll_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    coupon_id INTEGER REFERENCES coupons(id) ON DELETE RESTRICT,
    change REAL NOT NULL,
    balance_after REAL NOT NULL,
    note TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    coupon_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    match_date TEXT NOT NULL,
    kickoff_time TEXT,
    league TEXT NOT NULL,
    league_name TEXT,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    market TEXT NOT NULL,
    model_prob REAL NOT NULL,
    odds REAL,
    value REAL,
    selected INTEGER NOT NULL DEFAULT 0,
    reliable INTEGER NOT NULL DEFAULT 0,
    reliability_note TEXT,
    actual_score TEXT,
    result_1x2 TEXT,
    result_o25 TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    action TEXT NOT NULL,
    message TEXT NOT NULL
);

"""

NEW_SELECTIONS_SQL = f"""
CREATE TABLE selections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    coupon_id INTEGER NOT NULL REFERENCES coupons(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    match_date TEXT NOT NULL,
    kickoff_time TEXT,
    league TEXT NOT NULL,
    league_name TEXT,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    market TEXT NOT NULL
        CHECK (market IN ({_MARKET_SQL})),
    odds REAL NOT NULL CHECK (odds >= 1.0),
    odds_source TEXT NOT NULL DEFAULT 'gercek'
        CHECK (odds_source IN ('gercek', 'tahmini', 'manuel')),
    model_prob REAL CHECK (model_prob IS NULL OR (model_prob >= 0 AND model_prob <= 1)),
    edge REAL,
    reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'won', 'lost', 'void')),
    actual_score TEXT,
    settled_at TEXT,
    result_note TEXT
);
"""


INDEXES_TRIGGERS_SQL = """
-- Gunde birden fazla bot kuponu olabilir (farkli modlarda).
-- Ayni gun + ayni mod kombinasyonu icin unique.
DROP INDEX IF EXISTS ux_bot_coupon_per_day;
DROP INDEX IF EXISTS ux_daily_coupon_per_day;
CREATE UNIQUE INDEX IF NOT EXISTS ux_daily_coupon_per_day_mode
    ON coupons(coupon_date, mode) WHERE type = 'bot' AND source = 'daily';

CREATE INDEX IF NOT EXISTS ix_coupons_date ON coupons(coupon_date);
CREATE INDEX IF NOT EXISTS ix_coupons_status ON coupons(status);
CREATE INDEX IF NOT EXISTS ix_coupons_source ON coupons(source);
CREATE INDEX IF NOT EXISTS ix_coupons_status_date ON coupons(status, coupon_date);
CREATE INDEX IF NOT EXISTS ix_selections_coupon ON selections(coupon_id);
CREATE INDEX IF NOT EXISTS ix_selections_status ON selections(status);
CREATE INDEX IF NOT EXISTS ix_selections_match
    ON selections(league, match_date, home_team, away_team);
CREATE INDEX IF NOT EXISTS ix_selections_league_date
    ON selections(league, match_date);
CREATE INDEX IF NOT EXISTS ix_ledger_coupon ON bankroll_ledger(coupon_id);
CREATE INDEX IF NOT EXISTS ix_predictions_date ON predictions(coupon_date);
CREATE INDEX IF NOT EXISTS ix_predictions_match
    ON predictions(league, match_date, home_team, away_team);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);

-- Snapshot alanlari sonradan degistirilemez. Trigger'lar her baslangicta
-- yeniden olusturulur; boylece eski veritabanlari da yeni semaya uyar.
DROP TRIGGER IF EXISTS trg_coupon_snapshot_immutable;
CREATE TRIGGER trg_coupon_snapshot_immutable
BEFORE UPDATE OF created_at, coupon_date, type, source, stake, odds_snapshot, bankroll_before
ON coupons
BEGIN
    SELECT RAISE(ABORT, 'Kupon snapshot alanlari degistirilemez');
END;

DROP TRIGGER IF EXISTS trg_selection_snapshot_immutable;
CREATE TRIGGER trg_selection_snapshot_immutable
BEFORE UPDATE OF coupon_id, created_at, match_date, kickoff_time, league,
    league_name, home_team, away_team, market, odds, model_prob, edge, reason
ON selections
BEGIN
    SELECT RAISE(ABORT, 'Secim snapshot alanlari degistirilemez');
END;

DROP TRIGGER IF EXISTS trg_coupons_no_delete;
CREATE TRIGGER trg_coupons_no_delete
BEFORE DELETE ON coupons
BEGIN
    SELECT RAISE(ABORT, 'Kupon silinemez; gerekirse void olarak isaretlenir');
END;

DROP TRIGGER IF EXISTS trg_selections_no_delete;
CREATE TRIGGER trg_selections_no_delete
BEFORE DELETE ON selections
BEGIN
    SELECT RAISE(ABORT, 'Secim silinemez');
END;

DROP TRIGGER IF EXISTS trg_ledger_immutable;
CREATE TRIGGER trg_ledger_immutable
BEFORE UPDATE ON bankroll_ledger
BEGIN
    SELECT RAISE(ABORT, 'Kasa kaydi degistirilemez');
END;

DROP TRIGGER IF EXISTS trg_ledger_no_delete;
CREATE TRIGGER trg_ledger_no_delete
BEFORE DELETE ON bankroll_ledger
BEGIN
    SELECT RAISE(ABORT, 'Kasa kaydi silinemez');
END;
"""


def connect(db_path: Path) -> sqlite3.Connection:
    """SQLite baglantisi acar ve gerekli PRAGMA'lari uygular."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _rebuild_selections(conn: sqlite3.Connection) -> None:
    """Eski market CHECK kisitini genisletir; veriyi korur."""
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.executescript(
            """
            DROP TRIGGER IF EXISTS trg_selection_snapshot_immutable;
            DROP TRIGGER IF EXISTS trg_selections_no_delete;
            DROP INDEX IF EXISTS ix_selections_coupon;
            DROP INDEX IF EXISTS ix_selections_status;
            DROP INDEX IF EXISTS ix_selections_match;
            DROP INDEX IF EXISTS ix_selections_league_date;
            """
        )
        conn.execute("ALTER TABLE selections RENAME TO selections_old")
        conn.executescript(NEW_SELECTIONS_SQL)
        old_columns = _table_columns(conn, "selections_old")
        common = [
            column
            for column in (
                "id",
                "coupon_id",
                "created_at",
                "match_date",
                "kickoff_time",
                "league",
                "league_name",
                "home_team",
                "away_team",
                "market",
                "odds",
                "model_prob",
                "edge",
                "reason",
                "status",
                "actual_score",
                "settled_at",
            )
            if column in old_columns
        ]
        column_list = ", ".join(common)
        conn.execute(
            f"INSERT INTO selections ({column_list}) "
            f"SELECT {column_list} FROM selections_old"
        )
        conn.execute(
            "UPDATE selections SET odds_source = 'manuel' "
            "WHERE coupon_id IN (SELECT id FROM coupons WHERE type = 'manual')"
        )
        conn.execute("DROP TABLE selections_old")
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.commit()


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Eski veritabanlarini yeni semaya tasir; kuponlari silmez."""
    coupon_columns = _table_columns(conn, "coupons")
    if "source" not in coupon_columns:
        conn.execute(
            "ALTER TABLE coupons ADD COLUMN source TEXT NOT NULL DEFAULT 'daily'"
        )
    if "mode" not in coupon_columns:
        conn.execute(
            "ALTER TABLE coupons ADD COLUMN mode TEXT NOT NULL DEFAULT 'dengeli'"
        )
    conn.execute(
        "UPDATE coupons SET source = 'manual' WHERE type = 'manual' AND source != 'manual'"
    )
    conn.execute("DROP INDEX IF EXISTS ux_bot_coupon_per_day")
    conn.execute("DROP INDEX IF EXISTS ux_daily_coupon_per_day")

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'selections'"
    ).fetchone()
    table_sql = str(row["sql"] or "") if row else ""
    if "MSX" not in table_sql:
        _rebuild_selections(conn)
    else:
        selection_columns = _table_columns(conn, "selections")
        if "odds_source" not in selection_columns:
            conn.execute(
                "ALTER TABLE selections ADD COLUMN odds_source TEXT NOT NULL DEFAULT 'gercek'"
            )
    if "result_note" not in selection_columns:
        conn.execute("ALTER TABLE selections ADD COLUMN result_note TEXT")
    prediction_columns = _table_columns(conn, "predictions")
    for col_def in (
        ("actual_score", "TEXT"),
        ("result_1x2", "TEXT"),
        ("result_o25", "TEXT"),
    ):
        if col_def[0] not in prediction_columns:
            conn.execute(
                f"ALTER TABLE predictions ADD COLUMN {col_def[0]} {col_def[1]}"
            )
    conn.commit()


def init_db(conn: sqlite3.Connection, initial_bankroll: float) -> None:
    """Semayi kurar, eski semayi tasir ve baslangic kasasini yazar."""
    conn.executescript(SCHEMA_SQL)
    _migrate_schema(conn)
    conn.executescript(INDEXES_TRIGGERS_SQL)
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('initial_bankroll', ?)",
            (str(round_money(initial_bankroll)),),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def get_current_bankroll(conn: sqlite3.Connection) -> float:
    """Baslangic kasasi + tum ledger hareketlerinin toplami."""
    initial = float(get_meta(conn, "initial_bankroll", "0") or 0)
    row = conn.execute("SELECT COALESCE(SUM(change), 0) AS total FROM bankroll_ledger").fetchone()
    return round_money(initial + float(row["total"]))


def log_event(
    conn: sqlite3.Connection,
    ts: str,
    level: str,
    action: str,
    message: str,
) -> None:
    """Onemli olaylari DB'ye yazar (UI'da gorunur)."""
    with conn:
        conn.execute(
            "INSERT INTO events (ts, level, action, message) VALUES (?, ?, ?, ?)",
            (ts, level.upper(), action, message),
        )


def insert_coupon(
    conn: sqlite3.Connection,
    *,
    created_at: str,
    coupon_date: str,
    type_: str,
    stake: float,
    odds_snapshot: float,
    selections: Sequence[Mapping[str, Any]],
    note: str | None = None,
    source: str | None = None,
    mode: str = "dengeli",
) -> tuple[int, float]:
    """Kuponu, secimlerini ve kasa hareketini tek islemde yazar.

    Dondurulen deger: (coupon_id, bankroll_before).
    source: daily (gunluk), live (canli) veya manual (elle).
    """
    if type_ not in {"bot", "manual"}:
        raise ValueError("Gecersiz kupon tipi")
    if source is None:
        source = "manual" if type_ == "manual" else "daily"
    if type_ == "manual":
        source = "manual"
    if source not in {"daily", "live", "manual"}:
        raise ValueError("Gecersiz kupon kaynagi")
    if source != "manual" and type_ != "bot":
        raise ValueError("Gunluk/canli kupon tipi bot olmali")
    if not selections:
        raise ValueError("Kuponda en az bir secim olmali")
    stake = round_money(stake)
    odds_snapshot = float(odds_snapshot)
    if stake <= 0:
        raise ValueError("Bahis tutari pozitif olmali")
    if odds_snapshot < 1.0:
        raise ValueError("Kupon orani 1.0'dan kucuk olamaz")

    with conn:
        bankroll_before = get_current_bankroll(conn)
        if stake > bankroll_before + 0.005:
            raise ValueError(
                f"Bahis tutari ({stake:.2f}) mevcut kasadan ({bankroll_before:.2f}) buyuk"
            )
        cursor = conn.execute(
            """
            INSERT INTO coupons
                (created_at, coupon_date, type, source, stake, odds_snapshot,
                 bankroll_before, status, note, mode)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                created_at,
                coupon_date,
                type_,
                source,
                stake,
                odds_snapshot,
                bankroll_before,
                note,
                mode,
            ),
        )
        coupon_id = int(cursor.lastrowid)
        for selection in selections:
            conn.execute(
                """
                INSERT INTO selections
                    (coupon_id, created_at, match_date, kickoff_time, league,
                     league_name, home_team, away_team, market, odds,
                     odds_source, model_prob, edge, reason, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    coupon_id,
                    created_at,
                    selection["match_date"],
                    selection.get("kickoff_time"),
                    selection["league"],
                    selection.get("league_name"),
                    selection["home_team"],
                    selection["away_team"],
                    selection["market"],
                    float(selection["odds"]),
                    selection.get("odds_source")
                    or ("manuel" if type_ == "manual" else "gercek"),
                    selection.get("model_prob"),
                    selection.get("edge"),
                    selection.get("reason"),
                ),
            )
        balance_after = round_money(bankroll_before - stake)
        conn.execute(
            """
            INSERT INTO bankroll_ledger (ts, coupon_id, change, balance_after, note)
            VALUES (?, ?, ?, ?, ?)
            """,
            (created_at, coupon_id, -stake, balance_after, f"Kupon #{coupon_id} bahsi"),
        )
    return coupon_id, bankroll_before


def add_predictions(
    conn: sqlite3.Connection,
    coupon_date: str,
    created_at: str,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    """Gunun model ciktilarini yazar; ayni gunun onceki ciktilarini yeniler."""
    with conn:
        conn.execute("DELETE FROM predictions WHERE coupon_date = ?", (coupon_date,))
        conn.executemany(
            """
            INSERT INTO predictions
                (coupon_date, created_at, match_date, kickoff_time, league,
                 league_name, home_team, away_team, market, model_prob, odds,
                 value, selected, reliable, reliability_note,
                 actual_score, result_1x2, result_o25)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    coupon_date,
                    created_at,
                    row["match_date"],
                    row.get("kickoff_time"),
                    row["league"],
                    row.get("league_name"),
                    row["home_team"],
                    row["away_team"],
                    row["market"],
                    float(row["model_prob"]),
                    row.get("odds"),
                    row.get("value"),
                    1 if row.get("selected") else 0,
                    1 if row.get("reliable") else 0,
                    row.get("reliability_note"),
                    row.get("actual_score"),
                    row.get("result_1x2"),
                    row.get("result_o25"),
                )
                for row in rows
            ],
        )


def get_pending_coupons(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM coupons WHERE status = 'pending' ORDER BY coupon_date, id"
    ).fetchall()


def get_selections_for_coupon(conn: sqlite3.Connection, coupon_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM selections WHERE coupon_id = ? ORDER BY match_date, id",
        (coupon_id,),
    ).fetchall()


def update_selection_result(
    conn: sqlite3.Connection,
    selection_id: int,
    *,
    status: str,
    actual_score: str | None,
    settled_at: str,
    result_note: str | None = None,
) -> None:
    """Sadece sonuc alanlarini gunceller; snapshot alanlarina dokunmaz."""
    if status not in {"won", "lost", "void"}:
        raise ValueError("Gecersiz secim sonucu")
    with conn:
        conn.execute(
            """
            UPDATE selections
            SET status = ?, actual_score = ?, settled_at = ?, result_note = ?
            WHERE id = ?
            """,
            (status, actual_score, settled_at, result_note, selection_id),
        )


def update_selection_note(
    conn: sqlite3.Connection,
    selection_id: int,
    note: str | None,
) -> None:
    """Bekleyen secime neden/uyari notu yazar; snapshot alanlarina dokunmaz."""
    with conn:
        conn.execute(
            "UPDATE selections SET result_note = ? WHERE id = ?",
            (note, selection_id),
        )


def update_predictions_result(
    conn: sqlite3.Connection,
    *,
    match_date: str,
    league: str,
    home_team: str,
    away_team: str,
    home_goals: int,
    away_goals: int,
    home_goals_ht: int | None = None,
    away_goals_ht: int | None = None,
    settled_at: str,
) -> int:
    """Bir mac icin tum predictions satirlarini gercek skor ve 1X2/O25 sonuc ile gunceller."""
    if home_goals > away_goals:
        result_1x2 = "H"
    elif home_goals < away_goals:
        result_1x2 = "A"
    else:
        result_1x2 = "D"
    total = home_goals + away_goals
    result_o25 = "O25" if total > 2.5 else "U25"
    actual = f"{home_goals}-{away_goals}"
    if home_goals_ht is not None and away_goals_ht is not None:
        actual += f" (IY {home_goals_ht}-{away_goals_ht})"
    with conn:
        cursor = conn.execute(
            """
            UPDATE predictions
            SET actual_score = ?, result_1x2 = ?, result_o25 = ?
            WHERE match_date = ? AND league = ? AND home_team = ? AND away_team = ?
            """,
            (actual, result_1x2, result_o25, match_date, league, home_team, away_team),
        )
    return cursor.rowcount


def settle_coupon(
    conn: sqlite3.Connection,
    coupon_id: int,
    *,
    status: str,
    settled_odds: float,
    payout: float,
    settled_at: str,
    note: str | None = None,
) -> bool:
    """Kuponu sonuclandirir ve varsa odemeyi kasa defterine yazar.

    Ayni kupon iki kez odeme almaz (idempotent).
    """
    if status not in {"won", "lost", "void"}:
        raise ValueError("Gecersiz kupon sonucu")
    payout = round_money(max(0.0, payout))
    with conn:
        row = conn.execute(
            "SELECT status FROM coupons WHERE id = ?", (coupon_id,)
        ).fetchone()
        if row is None or row["status"] != "pending":
            return False
        conn.execute(
            """
            UPDATE coupons
            SET status = ?, settled_odds = ?, payout = ?, settled_at = ?,
                settlement_note = ?
            WHERE id = ?
            """,
            (status, float(settled_odds), payout, settled_at, note, coupon_id),
        )
        if payout > 0:
            balance = get_current_bankroll(conn)
            balance_after = round_money(balance + payout)
            conn.execute(
                """
                INSERT INTO bankroll_ledger (ts, coupon_id, change, balance_after, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    settled_at,
                    coupon_id,
                    payout,
                    balance_after,
                    note or f"Kupon #{coupon_id} odemesi",
                ),
            )
    return True
