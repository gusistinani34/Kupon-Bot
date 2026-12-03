from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from kupon.data.base import MatchRecord
from kupon.db import add_predictions, insert_coupon, update_predictions_result
from kupon.utils import iso_now
from kupon.settlement import settle_pending
from kupon.stats import (
    _max_drawdown,
    _streaks,
    dashboard_stats,
    hit_summary,
    match_predictions_from_db,
    odds_source_breakdown,
    results_df,
    upcoming_matches_from_predictions,
)


class FakeProvider:
    def __init__(self, records):
        self.records = records

    def get_fixtures(self):
        return []

    def get_results(self, season_codes):
        return self.records


def test_empty_dashboard_stats(conn):
    stats = dashboard_stats(conn)
    assert stats["current_bankroll"] == 2000.0
    assert stats["total_coupons"] == 0
    assert stats["coupon_hit_pct"] == 0.0
    assert stats["roi_pct"] == 0.0
    assert stats["max_drawdown"] == 0.0


def test_dashboard_stats_after_win(conn, config):
    today = date(2026, 11, 8)
    record = MatchRecord(today, "E0", "A", "B", 2, 1, {})
    selections = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Test",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "odds": 1.80,
            "model_prob": 0.6,
            "edge": 0.08,
            "reason": "test",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Test",
            "home_team": "A",
            "away_team": "B",
            "market": "O25",
            "odds": 1.50,
            "model_prob": 0.7,
            "edge": 0.05,
            "reason": "test",
        },
    ]
    insert_coupon(
        conn,
        created_at="2026-11-08T09:00:00+03:00",
        coupon_date=today.isoformat(),
        type_="bot",
        stake=100.0,
        odds_snapshot=2.70,
        selections=selections,
        note="test",
    )
    settle_pending(conn, config, FakeProvider([record]), today_date=today)

    stats = dashboard_stats(conn)
    assert stats["won_coupons"] == 1
    assert stats["coupon_hit_pct"] == 100.0
    assert stats["selection_hit_pct"] == 100.0
    assert stats["current_bankroll"] == 2170.0
    assert stats["profit"] == 170.0
    assert stats["roi_pct"] == pytest.approx(170.0)


def test_streak_calculation():
    longest_win, longest_loss, current = _streaks(
        ["won", "won", "lost", "lost", "lost", "won"]
    )
    assert longest_win == 2
    assert longest_loss == 3
    assert current == 1


def test_max_drawdown():
    series = pd.DataFrame({"balance": [2000.0, 1900.0, 2100.0, 1800.0, 2200.0]})
    amount, percent = _max_drawdown(series)
    assert amount == 300.0
    assert percent == pytest.approx(100.0 * 300.0 / 2100.0)


def test_upcoming_matches_from_predictions_reads_sqlite_only(conn):
    today = date(2026, 11, 8)
    tomorrow = today + timedelta(days=1)
    rows = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "model_prob": 0.55,
            "odds": 2.00,
            "value": 1.10,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS2",
            "model_prob": 0.30,
            "odds": 3.50,
            "value": 1.05,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
        },
    ]
    add_predictions(conn, today.isoformat(), iso_now("Europe/Istanbul"), rows)

    frame = upcoming_matches_from_predictions(conn, today, tomorrow)
    assert not frame.empty
    assert len(frame) == 1
    assert frame.iloc[0]["ms1_odds"] == 2.00
    assert frame.iloc[0]["ms2_odds"] == 3.50
    assert frame.iloc[0]["ms1_prob"] == 0.55


def test_match_predictions_from_db_reads_sqlite_only(conn):
    today = date(2026, 11, 8)
    rows = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "model_prob": 0.55,
            "odds": 2.00,
            "value": 1.10,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "KG",
            "model_prob": 0.48,
            "odds": None,
            "value": None,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
        },
    ]
    add_predictions(conn, today.isoformat(), iso_now("Europe/Istanbul"), rows)

    result = match_predictions_from_db(
        conn, today.isoformat(), "E0", "A", "B"
    )
    markets = {r["market"] for r in result}
    assert markets == {"MS1", "KG"}
    ms1 = [r for r in result if r["market"] == "MS1"][0]
    assert ms1["model_prob"] == 0.55
    assert ms1["odds"] == 2.00
    kg = [r for r in result if r["market"] == "KG"][0]
    assert kg["odds"] is None


def test_results_df_returns_only_settled(conn):
    today = date(2026, 11, 8)
    rows = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "model_prob": 0.55,
            "odds": 2.00,
            "value": 1.10,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
            "actual_score": "2-1",
            "result_1x2": "H",
            "result_o25": "O25",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS2",
            "model_prob": 0.30,
            "odds": 3.50,
            "value": 1.05,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
            "actual_score": None,
            "result_1x2": None,
            "result_o25": None,
        },
    ]
    add_predictions(conn, today.isoformat(), iso_now("Europe/Istanbul"), rows)

    df = results_df(conn)
    assert len(df) == 1
    assert df.iloc[0]["actual_score"] == "2-1"
    assert df.iloc[0]["result_label"] == "Ev"
    assert df.iloc[0]["o25_label"] == "2.5 Üst"


def test_hit_summary(conn):
    today = date(2026, 11, 8)
    rows = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "model_prob": 0.55,
            "odds": 2.00,
            "value": 1.10,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
            "actual_score": "2-1",
            "result_1x2": "H",
            "result_o25": "O25",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "model_prob": 0.55,
            "odds": 2.00,
            "value": 1.05,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
            "actual_score": None,
            "result_1x2": None,
            "result_o25": None,
        },
    ]
    add_predictions(conn, today.isoformat(), iso_now("Europe/Istanbul"), rows)

    summary = hit_summary(conn, 30)
    assert summary["n"] == 1
    assert summary["hit_1x2"] == 1
    assert summary["hit_o25"] == 1


def test_update_predictions_result(conn):
    today = date(2026, 11, 8)
    rows = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "model_prob": 0.55,
            "odds": 2.00,
            "value": 1.10,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "O25",
            "model_prob": 0.60,
            "odds": 1.90,
            "value": 1.14,
            "selected": 0,
            "reliable": 1,
            "reliability_note": "",
        },
    ]
    add_predictions(conn, today.isoformat(), iso_now("Europe/Istanbul"), rows)

    count = update_predictions_result(
        conn,
        match_date=today.isoformat(),
        league="E0",
        home_team="A",
        away_team="B",
        home_goals=2,
        away_goals=1,
        settled_at=iso_now("Europe/Istanbul"),
    )
    assert count == 2

    df = results_df(conn)
    assert len(df) == 2
    o25_row = df[df["market"] == "O25"].iloc[0]
    assert o25_row["result_label"] == "Ev"
    assert o25_row["o25_label"] == "2.5 Üst"


def test_odds_source_breakdown(conn):
    from kupon.db import insert_coupon
    from kupon.utils import iso_now

    today = date(2026, 11, 8)
    selections = [
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "MS1",
            "odds": 2.00,
            "odds_source": "gercek",
            "model_prob": 0.55,
            "edge": 0.10,
            "reason": "test",
        },
        {
            "match_date": today.isoformat(),
            "kickoff_time": "19:00",
            "league": "E0",
            "league_name": "Premier League",
            "home_team": "A",
            "away_team": "B",
            "market": "O25",
            "odds": 1.90,
            "odds_source": "tahmini",
            "model_prob": 0.60,
            "edge": 0.14,
            "reason": "test",
        },
    ]
    insert_coupon(
        conn,
        created_at=iso_now("Europe/Istanbul"),
        coupon_date=today.isoformat(),
        type_="bot",
        stake=100.0,
        odds_snapshot=3.80,
        selections=selections,
        note="test",
        source="daily",
    )

    breakdown = odds_source_breakdown(conn)
    assert "gercek" in breakdown
    assert "tahmini" in breakdown
    assert breakdown["gercek"]["coupons"] == 1
    assert breakdown["tahmini"]["coupons"] == 1
    assert breakdown["gercek"]["selections"] == 1
    assert breakdown["tahmini"]["selections"] == 1


def test_model_config_hash_deterministic():
    from kupon.config import ModelConfig
    from kupon.model_store import _config_hash

    c1 = ModelConfig()
    c2 = ModelConfig()
    assert _config_hash(c1) == _config_hash(c2)

    c3 = ModelConfig(elo_k=30.0)
    assert _config_hash(c3) != _config_hash(c1)
