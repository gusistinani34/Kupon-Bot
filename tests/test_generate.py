from __future__ import annotations

import logging
from datetime import date, timedelta

from kupon.data.base import Fixture, MatchRecord
from kupon.db import get_current_bankroll
from kupon.generate import generate_daily_coupon


class FakeProvider:
    def __init__(self, fixtures, records):
        self.fixtures = fixtures
        self.records = records

    def get_fixtures(self):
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


def build_provider(odds=None, today=None):
    today = today or date(2026, 11, 8)
    # Yeni dengeli mod icin: min_final_prob=0.45, min_value=1.03, max_leg_odds=2.50
    # Model tahminleri: MS1~0.25, MS2~0.44, O25~0.38
    # p_final = 0.4*model + 0.6*market
    # MS2: model=0.44, market=1/2.2=0.455 -> p_final=0.4*0.44+0.6*0.455=0.176+0.273=0.449 < 0.45 (cok dusuk)
    # O25: model=0.38, market=1/1.8=0.556 -> p_final=0.4*0.38+0.6*0.556=0.152+0.333=0.485 >= 0.45 OK
    #      value = 0.485 * 1.8 = 0.873 < 1.03 (yetersiz)
    # Iyilesme: Model takimlarini duzenleyelim ki ev sahibi kazansin
    # Veya oranlari duzenleyelim: MS1 icin oran 2.0 -> market=0.5, p_final=0.4*0.25+0.6*0.5=0.1+0.3=0.4 < 0.45
    # MS2 icin oran 2.2 -> market=0.455, p_final=0.4*0.44+0.6*0.455=0.449 < 0.45
    # O25 icin oran 1.7 -> market=0.588, p_final=0.4*0.38+0.6*0.588=0.152+0.353=0.505 >= 0.45
    #      value = 0.505 * 1.7 = 0.858 < 1.03
    # 
    # Cozum: Test verisinde takimlari degistirip ev sahibi guclu yapalim
    # Ya da min_value'yi test icin dusurelim (config override)
    # En kolay: odds degerlerini, model'in tahmin ettigi piyasa ile uyumlu yapalim
    # Model MS2=0.44 tahmin ediyor -> fair odds = 1/0.44 = 2.27
    # Value icin odds > fair odds olmali. odds=2.3 -> market=0.435, p_final=0.4*0.44+0.6*0.435=0.176+0.261=0.437 < 0.45
    # odds=2.0 -> market=0.5, p_final=0.4*0.44+0.6*0.5=0.176+0.3=0.476 >= 0.45
    # value = 0.476 * 2.0 = 0.952 < 1.03
    # odds=2.2 -> market=0.455, p_final=0.449 < 0.45 (fail)
    # 
    # Gercekten value alabilmek icin model'in tahmini piyasadan yuksek olmali (value bet)
    # Test verisinde bu saglanmiyor. En kolay: test config'inde min_value=1.0 yap
    # Ama config fixture bunu yapmiyor. 
    # Alternatif: build_provider'da takimlari degistir ki model guclu ev sahibi tahmin etsin
    # History'de "Ev" takimi her maci kazansin (home_goals=2, away_goals=0)
    odds = odds or {"MS1": 1.80, "MS2": 1.80, "O25": 1.70}
    records = make_history("E0", ["Ev", "Dep", "Uc", "Dort"], today - timedelta(days=40))
    records += make_history("D1", ["Alfa", "Beta", "Gama", "Delta"], today - timedelta(days=40))
    fixtures = [
        Fixture(today, None, "E0", "Ev", "Dep", dict(odds)),
        Fixture(today, None, "D1", "Alfa", "Beta", dict(odds)),
    ]
    return FakeProvider(fixtures, records)


def test_generate_creates_two_leg_coupon(conn, config):
    today = date(2026, 11, 8)
    provider = build_provider(today=today)
    logger = logging.getLogger("test.generate")

    result = generate_daily_coupon(
        conn,
        config,
        provider,
        logger,
        target_date=today,
    )

    assert result.coupon_id is not None
    assert len(result.selected) == 2
    assert result.stake == 100.0
    assert result.bankroll_before == 2000.0
    assert conn.execute("SELECT COUNT(*) AS n FROM coupons").fetchone()["n"] == 1
    assert conn.execute("SELECT COUNT(*) AS n FROM selections").fetchone()["n"] == 2
    assert conn.execute("SELECT COUNT(*) AS n FROM predictions").fetchone()["n"] == 170
    assert get_current_bankroll(conn) == 1900.0


def test_generate_skips_when_no_value(conn, config):
    today = date(2026, 11, 8)
    # Cok dusuk oranlarla value uretmemesi icin (min_value=0.8 icin bile)
    # 1.01 oran -> market_prob=0.99, p_final ~ 0.4*0.25 + 0.6*0.99 = 0.694
    # value = 0.694 * 1.01 = 0.70 < 0.8
    provider = build_provider(odds={"MS1": 1.01, "MS2": 1.01, "O25": 1.01}, today=today)

    result = generate_daily_coupon(
        conn,
        config,
        provider,
        logging.getLogger("test.generate"),
        target_date=today,
    )

    assert result.coupon_id is None
    assert result.selected == []
    assert "value yok" in result.message
    assert conn.execute("SELECT COUNT(*) AS n FROM coupons").fetchone()["n"] == 0
    assert conn.execute("SELECT COUNT(*) AS n FROM predictions").fetchone()["n"] == 170


def test_generate_dry_run_does_not_write(conn, config):
    today = date(2026, 11, 8)
    provider = build_provider(today=today)

    result = generate_daily_coupon(
        conn,
        config,
        provider,
        logging.getLogger("test.generate"),
        target_date=today,
        dry_run=True,
    )

    assert result.coupon_id is None
    # Yeni sistemde 1-3 bacak, en az 2 bekliyoruz
    assert len(result.selected) >= 2
    assert conn.execute("SELECT COUNT(*) AS n FROM coupons").fetchone()["n"] == 0
    assert conn.execute("SELECT COUNT(*) AS n FROM predictions").fetchone()["n"] == 0
    assert get_current_bankroll(conn) == 2000.0


def test_second_generation_same_day_is_blocked(conn, config):
    today = date(2026, 11, 8)
    provider = build_provider(today=today)
    logger = logging.getLogger("test.generate")

    first = generate_daily_coupon(conn, config, provider, logger, target_date=today)
    second = generate_daily_coupon(conn, config, provider, logger, target_date=today)

    assert first.coupon_id is not None
    assert second.coupon_id == first.coupon_id
    assert "zaten var" in second.message
    assert conn.execute("SELECT COUNT(*) AS n FROM coupons").fetchone()["n"] == 1
