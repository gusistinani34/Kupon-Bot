from __future__ import annotations

import sqlite3

import pytest

from kupon.db import get_current_bankroll, insert_coupon


def selection_payload(**overrides):
    payload = {
        "match_date": "2026-11-08",
        "kickoff_time": "19:00",
        "league": "E0",
        "league_name": "Test Lig",
        "home_team": "Ev",
        "away_team": "Dep",
        "market": "MS1",
        "odds": 1.80,
        "model_prob": 0.60,
        "edge": 0.08,
        "reason": "test",
    }
    payload.update(overrides)
    return payload


def make_coupon(conn, *, type_="bot", coupon_date="2026-11-08", selections=None):
    return insert_coupon(
        conn,
        created_at="2026-11-08T09:00:00+03:00",
        coupon_date=coupon_date,
        type_=type_,
        stake=100.0,
        odds_snapshot=1.80,
        selections=selections or [selection_payload()],
        note="test",
    )


def test_insert_coupon_deducts_stake(conn):
    coupon_id, bankroll_before = make_coupon(conn)
    assert coupon_id == 1
    assert bankroll_before == 2000.0
    assert get_current_bankroll(conn) == 1900.0


def test_snapshot_fields_cannot_be_updated(conn):
    coupon_id, _ = make_coupon(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE selections SET odds = 3.0 WHERE coupon_id = ?", (coupon_id,))
        conn.commit()
    conn.rollback()


def test_coupon_snapshot_cannot_be_updated(conn):
    coupon_id, _ = make_coupon(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE coupons SET stake = 500.0 WHERE id = ?", (coupon_id,))
        conn.commit()
    conn.rollback()


def test_coupons_cannot_be_deleted(conn):
    coupon_id, _ = make_coupon(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM coupons WHERE id = ?", (coupon_id,))
        conn.commit()
    conn.rollback()


def test_only_one_bot_coupon_per_day(conn):
    make_coupon(conn)
    with pytest.raises(sqlite3.IntegrityError):
        make_coupon(conn)
    conn.rollback()


def test_manual_coupons_can_share_a_day(conn):
    make_coupon(conn, type_="manual")
    make_coupon(conn, type_="manual")
    assert conn.execute("SELECT COUNT(*) AS n FROM coupons").fetchone()["n"] == 2
