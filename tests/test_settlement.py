from __future__ import annotations

import math
from datetime import date, timedelta

from kupon.data.base import MatchRecord
from kupon.db import get_current_bankroll, insert_coupon
from kupon.settlement import settle_pending


class FakeProvider:
    def __init__(self, records):
        self.records = records

    def get_fixtures(self):
        return []

    def get_results(self, season_codes):
        return self.records


def payload(match_date, home, away, market, odds, league="E0"):
    return {
        "match_date": match_date.isoformat(),
        "kickoff_time": "19:00",
        "league": league,
        "league_name": league,
        "home_team": home,
        "away_team": away,
        "market": market,
        "odds": odds,
        "model_prob": 0.5,
        "edge": 0.05,
        "reason": "test",
    }


def insert_test_coupon(conn, legs, coupon_date=None, stake=100.0, type_="bot"):
    if coupon_date is None:
        coupon_date = legs[0]["match_date"]
    odds = math.prod(leg["odds"] for leg in legs)
    return insert_coupon(
        conn,
        created_at=f"{coupon_date}T09:00:00+03:00",
        coupon_date=coupon_date,
        type_=type_,
        stake=stake,
        odds_snapshot=round(odds, 4),
        selections=legs,
        note="test",
    )


def test_all_legs_won_settles_coupon_and_pays(conn, config):
    today = date(2026, 11, 8)
    record = MatchRecord(today, "E0", "A", "B", 2, 1, {})
    legs = [
        payload(today, "A", "B", "MS1", 1.80),
        payload(today, "A", "B", "KG", 1.90),
        payload(today, "A", "B", "O25", 1.50),
    ]
    coupon_id, _ = insert_test_coupon(conn, legs)

    summary = settle_pending(conn, config, FakeProvider([record]), today_date=today)

    assert summary.coupons_settled == 1
    assert summary.selections_settled == 3
    assert summary.won == 3
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    assert coupon["status"] == "won"
    assert coupon["payout"] == round(100.0 * 1.80 * 1.90 * 1.50, 2)
    assert get_current_bankroll(conn) == round(2000.0 - 100.0 + coupon["payout"], 2)


def test_one_lost_leg_loses_coupon(conn, config):
    today = date(2026, 11, 8)
    record = MatchRecord(today, "E0", "A", "B", 1, 0, {})
    legs = [
        payload(today, "A", "B", "MS1", 1.80),
        payload(today, "A", "B", "KG", 2.00),
    ]
    coupon_id, _ = insert_test_coupon(conn, legs)

    summary = settle_pending(conn, config, FakeProvider([record]), today_date=today)

    assert summary.lost == 1
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    assert coupon["status"] == "lost"
    assert coupon["payout"] == 0.0
    assert get_current_bankroll(conn) == 1900.0


def test_old_missing_results_are_void_and_stake_refunded(conn, config):
    today = date(2026, 11, 8)
    old_day = today - timedelta(days=10)
    legs = [
        payload(old_day, "A", "B", "MS1", 1.80),
        payload(old_day, "C", "D", "MS2", 2.00),
    ]
    coupon_id, _ = insert_test_coupon(conn, legs, coupon_date=old_day.isoformat())

    summary = settle_pending(conn, config, FakeProvider([]), today_date=today)

    assert summary.void == 2
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    assert coupon["status"] == "void"
    assert coupon["payout"] == 100.0
    assert get_current_bankroll(conn) == 2000.0


def test_mixed_won_and_void_uses_effective_odds(conn, config):
    today = date(2026, 11, 8)
    old_day = today - timedelta(days=10)
    record = MatchRecord(today, "E0", "A", "B", 2, 1, {})
    legs = [
        payload(today, "A", "B", "MS1", 1.80),
        payload(old_day, "C", "D", "MS2", 2.00),
    ]
    coupon_id, _ = insert_test_coupon(conn, legs, coupon_date=today.isoformat())

    summary = settle_pending(conn, config, FakeProvider([record]), today_date=today)

    assert summary.won == 1
    assert summary.void == 1
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    assert coupon["status"] == "won"
    assert coupon["settled_odds"] == 1.8
    assert coupon["payout"] == 180.0
    assert get_current_bankroll(conn) == 2080.0


def test_future_match_stays_pending(conn, config):
    today = date(2026, 11, 8)
    legs = [
        payload(today, "A", "B", "MS1", 1.80),
        payload(today, "C", "D", "MS2", 2.00),
    ]
    coupon_id, _ = insert_test_coupon(conn, legs)

    summary = settle_pending(conn, config, FakeProvider([]), today_date=today)

    assert summary.pending == 2
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    assert coupon["status"] == "pending"
    assert get_current_bankroll(conn) == 1900.0


def test_settlement_is_idempotent(conn, config):
    today = date(2026, 11, 8)
    record = MatchRecord(today, "E0", "A", "B", 2, 1, {})
    legs = [payload(today, "A", "B", "MS1", 1.80), payload(today, "A", "B", "O25", 1.50)]
    insert_test_coupon(conn, legs)

    first = settle_pending(conn, config, FakeProvider([record]), today_date=today)
    balance_after_first = get_current_bankroll(conn)
    second = settle_pending(conn, config, FakeProvider([record]), today_date=today)

    assert first.coupons_settled == 1
    assert second.coupons_settled == 0
    assert get_current_bankroll(conn) == balance_after_first


def test_rescheduled_match_within_window_is_found(conn, config):
    today = date(2026, 11, 8)
    original_day = today - timedelta(days=1)
    record = MatchRecord(today, "E0", "A", "B", 3, 0, {})
    legs = [payload(original_day, "A", "B", "MS1", 1.80), payload(original_day, "C", "D", "MS2", 2.00)]
    coupon_id, _ = insert_test_coupon(conn, legs, coupon_date=original_day.isoformat())

    summary = settle_pending(conn, config, FakeProvider([record]), today_date=today)

    assert summary.won == 1
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    assert coupon["status"] == "pending"


def test_pending_selection_note_mentions_last_control(conn, config):
    today = date(2026, 11, 8)
    legs = [
        payload(today, "A", "B", "MS1", 1.80),
        payload(today, "C", "D", "MS2", 2.00),
    ]
    insert_test_coupon(conn, legs)

    settle_pending(conn, config, FakeProvider([]), today_date=today)

    note = conn.execute(
        "SELECT result_note FROM selections WHERE home_team = 'A'"
    ).fetchone()["result_note"]
    assert note is not None
    assert "son kontrol" in note

