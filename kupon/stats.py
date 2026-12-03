"""Arayuz ve CLI icin okuma/sorgulama ve istatistik hesaplari."""

from __future__ import annotations

import sqlite3
from typing import Any

import pandas as pd

from .db import get_current_bankroll, get_meta
from .leagues import league_name
from .markets import MARKET_LABELS, MARKETS
from .utils import round_money

STATUS_LABELS = {
    "pending": "Beklemede",
    "won": "Kazandı",
    "lost": "Kaybetti",
    "void": "İptal",
}

TYPE_LABELS = {"bot": "Bot", "manual": "Manuel"}
SOURCE_LABELS = {"daily": "Günlük", "live": "Canlı", "manual": "Manuel"}


def coupons_df(conn: sqlite3.Connection) -> pd.DataFrame:
    frame = pd.read_sql_query(
        """
        SELECT c.*,
               COUNT(s.id) AS leg_count
        FROM coupons c
        LEFT JOIN selections s ON s.coupon_id = c.id
        GROUP BY c.id
        ORDER BY c.coupon_date DESC, c.id DESC
        """,
        conn,
    )
    if frame.empty:
        return frame
    frame["status_label"] = frame["status"].map(STATUS_LABELS).fillna(frame["status"])
    frame["type_label"] = frame["type"].map(TYPE_LABELS).fillna(frame["type"])
    if "source" not in frame.columns:
        frame["source"] = frame["type"].map(
            {"manual": "manual", "bot": "daily"}
        ).fillna("daily")
    frame["source_label"] = frame["source"].map(SOURCE_LABELS).fillna(frame["source"])
    frame["profit"] = None
    settled_mask = frame["status"].isin(["won", "lost", "void"])
    frame.loc[settled_mask, "profit"] = (
        frame.loc[settled_mask, "payout"].fillna(0) - frame.loc[settled_mask, "stake"]
    )
    return frame


def selections_df(conn: sqlite3.Connection) -> pd.DataFrame:
    frame = pd.read_sql_query(
        """
        SELECT s.*, c.coupon_date, c.type AS coupon_type, c.status AS coupon_status
        FROM selections s
        JOIN coupons c ON c.id = s.coupon_id
        ORDER BY c.coupon_date DESC, s.id
        """,
        conn,
    )
    if frame.empty:
        return frame
    frame["status_label"] = frame["status"].map(STATUS_LABELS).fillna(frame["status"])
    frame["market_label"] = frame["market"].map(MARKET_LABELS).fillna(frame["market"])
    if "odds_source" in frame.columns:
        frame["odds_source_label"] = frame["odds_source"].map(
            {"gercek": "Gerçek", "tahmini": "Tahmini", "manuel": "Manuel"}
        ).fillna(frame["odds_source"])
    else:
        frame["odds_source_label"] = "Gerçek"
    frame["league_name"] = frame.apply(
        lambda row: league_name(row["league"])
        if pd.isna(row.get("league_name"))
        else row.get("league_name"),
        axis=1,
    )
    return frame


def get_today_coupon(
    conn: sqlite3.Connection, coupon_date: str
) -> tuple[sqlite3.Row | None, list[sqlite3.Row]]:
    coupon = conn.execute(
        """
        SELECT * FROM coupons
        WHERE coupon_date = ? AND type = 'bot'
        ORDER BY id DESC LIMIT 1
        """,
        (coupon_date,),
    ).fetchone()
    if coupon is None:
        return None, []
    legs = conn.execute(
        "SELECT * FROM selections WHERE coupon_id = ? ORDER BY match_date, id",
        (int(coupon["id"]),),
    ).fetchall()
    return coupon, legs


def get_coupon_details(
    conn: sqlite3.Connection, coupon_id: int
) -> tuple[sqlite3.Row | None, list[sqlite3.Row]]:
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    if coupon is None:
        return None, []
    legs = conn.execute(
        "SELECT * FROM selections WHERE coupon_id = ? ORDER BY match_date, id",
        (coupon_id,),
    ).fetchall()
    return coupon, legs


def predictions_df(conn: sqlite3.Connection, coupon_date: str) -> pd.DataFrame:
    frame = pd.read_sql_query(
        """
        SELECT * FROM predictions
        WHERE coupon_date = ?
        ORDER BY league, kickoff_time, home_team, market
        """,
        conn,
        params=(coupon_date,),
    )
    if frame.empty:
        return frame
    frame["market_label"] = frame["market"].map(MARKET_LABELS).fillna(frame["market"])
    frame["league_name"] = frame.apply(
        lambda row: league_name(row["league"])
        if pd.isna(row.get("league_name"))
        else row.get("league_name"),
        axis=1,
    )
    return frame


def upcoming_matches_from_predictions(
    conn: sqlite3.Connection,
    start_date: date,
    end_date: date,
) -> pd.DataFrame:
    """Goruntuleme icin sadece SQLite'dan (predictions tablosundan) yaklasan maclari dondurur.

    Ag cagrisi yapilmaz. Tek satir basina bir mac; MS1/MSX/MS2/O25/U25 oranlari
    ve model olasilikleri sutunlari olarak daz ayrilmistir.
    """
    frame = pd.read_sql_query(
        """
        SELECT
            match_date,
            kickoff_time,
            league,
            league_name,
            home_team,
            away_team,
            MAX(CASE WHEN market = 'MS1' THEN odds END) AS ms1_odds,
            MAX(CASE WHEN market = 'MSX' THEN odds END) AS msx_odds,
            MAX(CASE WHEN market = 'MS2' THEN odds END) AS ms2_odds,
            MAX(CASE WHEN market = 'O25' THEN odds END) AS o25_odds,
            MAX(CASE WHEN market = 'U25' THEN odds END) AS u25_odds,
            MAX(CASE WHEN market = 'MS1' THEN model_prob END) AS ms1_prob,
            MAX(CASE WHEN market = 'MSX' THEN model_prob END) AS msx_prob,
            MAX(CASE WHEN market = 'MS2' THEN model_prob END) AS ms2_prob,
            MAX(CASE WHEN market = 'O25' THEN model_prob END) AS o25_prob,
            MAX(CASE WHEN market = 'U25' THEN model_prob END) AS u25_prob,
            MAX(reliable) AS reliable,
            MAX(reliability_note) AS reliability_note
        FROM predictions
        WHERE match_date >= ? AND match_date <= ?
        GROUP BY match_date, kickoff_time, league, home_team, away_team
        ORDER BY match_date, kickoff_time, league, home_team
        """,
        conn,
        params=(start_date.isoformat(), end_date.isoformat()),
    )
    if frame.empty:
        return frame
    frame["market_label"] = frame.apply(
        lambda row: league_name(row["league"]) if pd.isna(row.get("league_name")) else row.get("league_name"),
        axis=1,
    )
    return frame


def match_predictions_from_db(
    conn: sqlite3.Connection,
    match_date: str,
    league: str,
    home_team: str,
    away_team: str,
) -> list[dict]:
    """Tek mac icin tum piyasa tahminlerini SQLite'dan dondurur. Ag yok."""
    rows = conn.execute(
        """
        SELECT market, model_prob, odds, reliable, reliability_note
        FROM predictions
        WHERE match_date = ? AND league = ? AND home_team = ? AND away_team = ?
        ORDER BY market
        """,
        (match_date, league, home_team, away_team),
    ).fetchall()
    return [dict(row) for row in rows]


def results_df(
    conn: sqlite3.Connection,
    days: int | None = None,
) -> pd.DataFrame:
    """Sonuclanmis tahminleri dondurur: mac, skor, model tahmini, tuttu/yatti.

    `days` verildiyse son N gun icindeki maclar filtrelenir.
    """
    query = """
        SELECT
            match_date,
            kickoff_time,
            league,
            league_name,
            home_team,
            away_team,
            market,
            model_prob,
            odds,
            actual_score,
            result_1x2,
            result_o25,
            reliable,
            reliability_note
        FROM predictions
        WHERE actual_score IS NOT NULL
    """
    params: list = []
    if days is not None:
        from datetime import date, timedelta

        cutoff = (date.today() - timedelta(days=days)).isoformat()
        query += " AND match_date >= ?"
        params.append(cutoff)
    query += " ORDER BY match_date DESC, league, home_team, market"

    frame = pd.read_sql_query(query, conn, params=params)
    if frame.empty:
        return frame
    frame["league_name"] = frame.apply(
        lambda row: league_name(row["league"])
        if pd.isna(row.get("league_name"))
        else row.get("league_name"),
        axis=1,
    )
    frame["result_label"] = frame["result_1x2"].map(
        {"H": "Ev", "D": "Berabere", "A": "Dep"}
    ).fillna("-")
    frame["o25_label"] = frame["result_o25"].map(
        {"O25": "2.5 Üst", "U25": "2.5 Alt"}
    ).fillna("-")
    frame["model_pct"] = frame["model_prob"].apply(
        lambda p: f"%{float(p) * 100:.1f}" if p is not None else "-"
    )
    return frame


def hit_summary(
    conn: sqlite3.Connection,
    days: int,
) -> dict[str, float | int]:
    """Son N gun icin 1X2 ve O25 isabet oranini hesaplar."""
    frame = results_df(conn, days=days)
    if frame.empty:
        return {"n": 0, "hit_1x2": 0, "hit_o25": 0}
    n = len(frame)
    hit_1x2 = int((frame["result_1x2"].notna()).sum())
    hit_o25 = int((frame["result_o25"].notna()).sum())
    return {"n": n, "hit_1x2": hit_1x2, "hit_o25": hit_o25}
    return pd.read_sql_query(
        "SELECT * FROM events ORDER BY id DESC LIMIT ?",
        conn,
        params=(int(limit),),
    )


def last_event(conn: sqlite3.Connection, action: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM events WHERE action = ? ORDER BY id DESC LIMIT 1",
        (action,),
    ).fetchone()


def events_df(conn: sqlite3.Connection, limit: int = 100) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT * FROM events ORDER BY id DESC LIMIT ?",
        conn,
        params=(int(limit),),
    )


def _percent(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return 100.0 * numerator / denominator


def _streaks(statuses: list[str]) -> tuple[int, int, int]:
    longest_win = 0
    longest_loss = 0
    current_win = 0
    current_loss = 0

    for status in statuses:
        if status == "won":
            current_win += 1
            current_loss = 0
        elif status == "lost":
            current_loss += 1
            current_win = 0
        else:
            continue
        longest_win = max(longest_win, current_win)
        longest_loss = max(longest_loss, current_loss)

    current = current_win if current_win > 0 else -current_loss
    return longest_win, longest_loss, current


def _bankroll_series(conn: sqlite3.Connection) -> pd.DataFrame:
    initial = float(get_meta(conn, "initial_bankroll", "0") or 0)
    ledger = pd.read_sql_query(
        "SELECT id, ts, change, balance_after, note FROM bankroll_ledger ORDER BY id",
        conn,
    )
    if ledger.empty:
        return pd.DataFrame(
            [{"ts": pd.Timestamp.now(), "balance": round_money(initial), "note": "Baslangic"}]
        )

    ledger["ts"] = pd.to_datetime(ledger["ts"], errors="coerce")
    ledger = ledger.dropna(subset=["ts"])
    if ledger.empty:
        return pd.DataFrame(
            [{"ts": pd.Timestamp.now(), "balance": round_money(initial), "note": "Baslangic"}]
        )
    first_ts = ledger.iloc[0]["ts"]
    start = pd.DataFrame(
        [{"ts": first_ts, "balance": round_money(initial), "note": "Baslangic"}]
    )
    ledger = ledger.rename(columns={"balance_after": "balance"})
    series = pd.concat(
        [start, ledger[["ts", "balance", "note"]]],
        ignore_index=True,
    )
    return series


def _max_drawdown(series: pd.DataFrame) -> tuple[float, float]:
    if series.empty:
        return 0.0, 0.0
    values = series["balance"].astype(float).tolist()
    peak = values[0]
    max_amount = 0.0
    max_pct = 0.0
    for value in values[1:]:
        peak = max(peak, value)
        if peak > 0:
            drawdown = peak - value
            drawdown_pct = drawdown / peak
            if drawdown > max_amount:
                max_amount = drawdown
                max_pct = drawdown_pct
    return round_money(max_amount), 100.0 * max_pct


def market_breakdown(conn: sqlite3.Connection) -> pd.DataFrame:
    selections = selections_df(conn)
    rows: list[dict[str, Any]] = []
    present = (
        [market for market in MARKETS if market in set(selections["market"])]
        if not selections.empty
        else list(MARKETS)
    )
    extras = (
        sorted(set(selections["market"]) - set(present))
        if not selections.empty
        else []
    )
    for market in [*present, *extras]:
        subset = selections[selections["market"] == market] if not selections.empty else selections
        won = int((subset["status"] == "won").sum()) if not subset.empty else 0
        lost = int((subset["status"] == "lost").sum()) if not subset.empty else 0
        pending = int((subset["status"] == "pending").sum()) if not subset.empty else 0
        void = int((subset["status"] == "void").sum()) if not subset.empty else 0
        rows.append(
            {
                "market": market,
                "market_label": MARKET_LABELS.get(market, market),
                "won": won,
                "lost": lost,
                "pending": pending,
                "void": void,
                "hit_pct": _percent(won, won + lost),
            }
        )
    return pd.DataFrame(rows)


def dashboard_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    coupons = coupons_df(conn)
    selections = selections_df(conn)
    initial = float(get_meta(conn, "initial_bankroll", "0") or 0)

    settled = coupons[coupons["status"].isin(["won", "lost"])] if not coupons.empty else coupons
    won_coupons = int((settled["status"] == "won").sum()) if not settled.empty else 0
    lost_coupons = int((settled["status"] == "lost").sum()) if not settled.empty else 0
    void_coupons = int((coupons["status"] == "void").sum()) if not coupons.empty else 0
    pending_coupons = int((coupons["status"] == "pending").sum()) if not coupons.empty else 0

    settled_selections = (
        selections[selections["status"].isin(["won", "lost"])]
        if not selections.empty
        else selections
    )
    selection_won = (
        int((settled_selections["status"] == "won").sum())
        if not settled_selections.empty
        else 0
    )
    selection_lost = (
        int((settled_selections["status"] == "lost").sum())
        if not settled_selections.empty
        else 0
    )

    total_staked = round_money(float(coupons["stake"].sum())) if not coupons.empty else 0.0
    settled_staked = (
        round_money(float(settled["stake"].sum())) if not settled.empty else 0.0
    )
    total_payout = (
        round_money(float(settled["payout"].fillna(0).sum())) if not settled.empty else 0.0
    )
    profit = round_money(total_payout - settled_staked)
    roi_pct = _percent(profit, settled_staked)
    pending_stake = (
        round_money(float(coupons.loc[coupons["status"] == "pending", "stake"].sum()))
        if not coupons.empty
        else 0.0
    )

    ordered = (
        settled.sort_values(["coupon_date", "id"]) if not settled.empty else settled
    )
    longest_win, longest_loss, current_streak = _streaks(
        ordered["status"].tolist() if not ordered.empty else []
    )

    bankroll = _bankroll_series(conn)
    max_dd, max_dd_pct = _max_drawdown(bankroll)
    current_bankroll = get_current_bankroll(conn)

    return {
        "initial_bankroll": round_money(initial),
        "current_bankroll": current_bankroll,
        "total_coupons": int(len(coupons)),
        "won_coupons": won_coupons,
        "lost_coupons": lost_coupons,
        "void_coupons": void_coupons,
        "pending_coupons": pending_coupons,
        "coupon_hit_pct": _percent(won_coupons, won_coupons + lost_coupons),
        "selection_won": selection_won,
        "selection_lost": selection_lost,
        "selection_hit_pct": _percent(selection_won, selection_won + selection_lost),
        "total_staked": total_staked,
        "settled_staked": settled_staked,
        "total_payout": total_payout,
        "profit": profit,
        "roi_pct": roi_pct,
        "pending_stake": pending_stake,
        "longest_win_streak": longest_win,
        "longest_loss_streak": longest_loss,
        "current_streak": current_streak,
        "max_drawdown": max_dd,
        "max_drawdown_pct": max_dd_pct,
        "bankroll_series": bankroll,
        "market_breakdown": market_breakdown(conn),
    }


def odds_source_breakdown(conn: sqlite3.Connection) -> dict[str, dict[str, float | int]]:
    """Secimleri oran kaynagina (gercek/tahmini) gore ayirip istatistik hesaplar."""
    selections = selections_df(conn)
    result: dict[str, dict[str, float | int]] = {}
    for source in ("gercek", "tahmini"):
        sub = selections[selections["odds_source"].eq(source)] if not selections.empty else selections.iloc[0:0]
        settled = sub[sub["status"].isin(["won", "lost"])] if not sub.empty else sub
        sel_won = int((settled["status"] == "won").sum()) if not settled.empty else 0
        sel_lost = int((settled["status"] == "lost").sum()) if not settled.empty else 0
        pending = int((sub["status"] == "pending").sum()) if not sub.empty else 0
        void = int((sub["status"] == "void").sum()) if not sub.empty else 0

        # Coupons that have at least one selection of this source
        coupon_ids = set(sub["coupon_id"]) if not sub.empty else set()
        coupons = coupons_df(conn)
        sub_coupons = coupons[coupons["id"].isin(coupon_ids)] if not coupons.empty else coupons.iloc[0:0]

        settled_c = sub_coupons[sub_coupons["status"].isin(["won", "lost"])] if not sub_coupons.empty else sub_coupons
        won = int((settled_c["status"] == "won").sum()) if not settled_c.empty else 0
        lost = int((settled_c["status"] == "lost").sum()) if not settled_c.empty else 0
        total_staked = round_money(float(sub_coupons["stake"].sum())) if not sub_coupons.empty else 0.0
        settled_staked = round_money(float(settled_c["stake"].sum())) if not settled_c.empty else 0.0
        total_payout = round_money(float(settled_c["payout"].fillna(0).sum())) if not settled_c.empty else 0.0
        profit = round_money(total_payout - settled_staked)
        roi_pct = _percent(profit, settled_staked)
        sel_hit = _percent(sel_won, sel_won + sel_lost)
        coupon_hit = _percent(won, won + lost)

        result[source] = {
            "coupons": int(len(sub_coupons)),
            "won": won,
            "lost": lost,
            "pending": pending,
            "void": void,
            "coupon_hit_pct": coupon_hit,
            "selections": int(len(sub)),
            "selection_won": sel_won,
            "selection_lost": sel_lost,
            "selection_hit_pct": sel_hit,
            "total_staked": total_staked,
            "settled_staked": settled_staked,
            "total_payout": total_payout,
            "profit": profit,
            "roi_pct": roi_pct,
        }
    return result
