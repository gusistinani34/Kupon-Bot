from __future__ import annotations

import pytest

from kupon.engine.elo import EloRatings


def test_equal_teams_have_equal_expectation_without_home_advantage():
    elo = EloRatings(home_advantage=0)
    assert elo.expected_home("A", "B") == pytest.approx(0.5)


def test_home_advantage_increases_home_expectation():
    elo = EloRatings(home_advantage=60)
    assert elo.expected_home("A", "B") > 0.5


def test_winner_gains_and_ratings_are_zero_sum():
    elo = EloRatings(home_advantage=0)
    before_home = elo.get("A")
    before_away = elo.get("B")
    elo.update("A", "B", 2, 0)
    assert elo.get("A") > before_home
    assert elo.get("B") < before_away
    assert elo.get("A") + elo.get("B") == pytest.approx(before_home + before_away)


def test_draw_helps_lower_rated_team():
    elo = EloRatings(home_advantage=0)
    elo.ratings["A"] = 1600.0
    elo.ratings["B"] = 1400.0
    elo.update("A", "B", 1, 1)
    assert elo.get("B") > 1400.0
    assert elo.get("A") < 1600.0


def test_season_regression_pulls_toward_mean():
    elo = EloRatings()
    elo.ratings["A"] = 2000.0
    elo.regress_to_mean(0.25)
    assert elo.get("A") == pytest.approx(1875.0)
