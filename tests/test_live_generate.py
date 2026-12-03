from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from kupon.data.base import Fixture, MatchRecord
from kupon.generate import generate_live_coupon


class FakeProvider:
    def __init__(self, fixtures, records):
        self.fixtures = fixtures
        self.records = records

    def get_fixtures(self, **_kwargs):
        return self.fixtures

    def get_results(self, season_codes):
        return self.records


def make_history(league: str, teams: list[str], start: date, count: int = 24):
    records = []
    for index in range(count):
        home = teams[index % len(teams)]
        away = teams[(index + 1) % len(teams)]
        home_goals = 2 if index % 3 == 0 else (1 if index % 3 == 1 else 0)
        away_goals = 1 if index % 4 == 0 else 0
        records.append(
            MatchRecord(
                date=start + timedelta(days=index),
                league=league,
                home=home,
                away=away,
                home_goals=home_goals,
                away_goals=away_goals,
                odds={},
            )
        )
    return records


def build_live_provider(now: datetime):
    start = now.date() - timedelta(days=40)
    # Test icin dusuk oranlar (value uretmesi icin)
    odds = {"MS1": 1.80, "MS2": 1.80, "O25": 1.70}
    leagues = [
        ("E0", ["Ev", "Dep", "Uc", "Dort"]),
        ("D1", ["Alfa", "Beta", "Gama", "Delta"]),
        ("I2", ["Milano", "Roma", "Torino", "Napoli"]),
        ("F2", ["Paris", "Lyon", "Marsilya", "Lens"]),
        ("E1", ["Leeds", "Derby", "Hull", "Stoke"]),
    ]
    records = []
    fixtures = []
    for league, teams in leagues:
        records.extend(make_history(league, teams, start))
        fixtures.append(
            Fixture(
                now.date(),
                (now - timedelta(minutes=45)).strftime("%H:%M"),
                league,
                teams[0],
                teams[1],
                dict(odds),
            )
        )
    return FakeProvider(fixtures, records)


def test_live_coupons_can_be_created_multiple_times_same_day(conn, config):
    now = datetime(2026, 11, 8, 20, 0, tzinfo=ZoneInfo(config.app.timezone))
    provider = build_live_provider(now)
    logger = logging.getLogger("test.live")

    first = generate_live_coupon(
        conn, config, provider, logger, target_date=now.date(), now=now
    )
    second = generate_live_coupon(
        conn, config, provider, logger, target_date=now.date(), now=now
    )
    third = generate_live_coupon(
        conn, config, provider, logger, target_date=now.date(), now=now
    )

    assert first.coupon_id is not None
    assert len(first.selected) >= 2
    assert first.source == "live"
    assert second.coupon_id is not None
    assert len(second.selected) >= 2
    assert second.source == "live"
    assert third.coupon_id is None

    rows = conn.execute(
        "SELECT id, source FROM coupons ORDER BY id"
    ).fetchall()
    assert len(rows) == 2
    assert [row["source"] for row in rows] == ["live", "live"]

    first_matches = {leg.match_key for leg in first.selected}
    second_matches = {leg.match_key for leg in second.selected}
    assert first_matches.isdisjoint(second_matches)


def test_live_generation_reports_when_no_live_match(conn, config):
    now = datetime(2026, 11, 8, 20, 0, tzinfo=ZoneInfo(config.app.timezone))
    start = now.date() - timedelta(days=40)
    records = make_history("E0", ["Ev", "Dep", "Uc", "Dort"], start)
    provider = FakeProvider(
        [
            Fixture(
                now.date(),
                "12:00",
                "E0",
                "Ev",
                "Dep",
                {"MS1": 2.4, "MS2": 2.4, "O25": 2.2},
            )
        ],
        records,
    )

    result = generate_live_coupon(
        conn, config, provider, logging.getLogger("test.live"), target_date=now.date(), now=now
    )

    assert result.coupon_id is None
    assert "canlı maç yok" in result.message.lower()
    assert conn.execute("SELECT COUNT(*) AS n FROM coupons").fetchone()["n"] == 0
