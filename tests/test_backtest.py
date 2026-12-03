from __future__ import annotations

import logging
from datetime import date, timedelta

import pytest

from kupon.backtest import (
    _binary_metric,
    _default_eval_season,
    _multiclass_metric,
    run_backtest,
)
from kupon.data.base import MatchRecord


class FakeProvider:
    def __init__(self, records):
        self.records = records

    def get_fixtures(self):
        return []

    def get_results(self, season_codes):
        return self.records


def make_season(league, teams, start, count=30):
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
                odds={"MS1": 2.4, "MS2": 2.4, "O25": 2.2},
            )
        )
    return records


def test_binary_metric_known_values():
    metric = _binary_metric([0.9, 0.1], [1, 0])
    assert metric.n == 2
    assert metric.brier == pytest.approx(0.01)
    assert metric.accuracy == pytest.approx(1.0)
    assert metric.log_loss == pytest.approx(0.10536)


def math_log(value):
    import math

    return math.log(value)


def test_multiclass_metric_known_values():
    metric = _multiclass_metric(
        [(0.8, 0.1, 0.1), (0.1, 0.2, 0.7)],
        [0, 2],
    )
    assert metric.n == 2
    assert metric.brier == pytest.approx(0.10)
    assert metric.accuracy == pytest.approx(1.0)


def test_default_eval_season_uses_last_complete_season():
    assert _default_eval_season(date(2026, 11, 8)) == "2526"
    assert _default_eval_season(date(2026, 6, 15)) == "2526"
    assert _default_eval_season(date(2026, 7, 15)) == "2526"


def test_run_backtest_end_to_end(tmp_path, config):
    training = []
    evaluation = []
    for league, teams in (
        ("E0", ["A", "B", "C", "D"]),
        ("D1", ["E", "F", "G", "H"]),
    ):
        training += make_season(league, teams, date(2025, 1, 1), count=30)
        evaluation += make_season(league, teams, date(2025, 8, 1), count=30)

    report = run_backtest(
        config,
        FakeProvider(training + evaluation),
        eval_season="2526",
        history_seasons=2,
        logger=logging.getLogger("test.backtest"),
        save=True,
    )

    assert report["matches_evaluated"] == 60
    assert report["metrics"]["1X2"]["n"] == 60
    assert report["metrics"]["O25"]["n"] == 60
    assert report["value_simulation"]["coupons"] >= 1
    assert report["files"]["report"].endswith(".json")
    assert (tmp_path / "reports").exists()
