from __future__ import annotations

from kupon.data.football_data_uk import FootballDataUkProvider


def test_odds_prefers_closing_columns(config):
    provider = FootballDataUkProvider(config)
    row = {
        "B365H": "2.00",
        "B365CH": "1.80",
        "B365A": "4.00",
        "B365CA": "3.50",
        "B365>2.5": "2.10",
        "B365C>2.5": "2.00",
    }
    assert provider._odds(row, closing=True) == {"MS1": 1.80, "MS2": 3.50, "O25": 2.00}


def test_odds_fixtures_use_opening_columns(config):
    provider = FootballDataUkProvider(config)
    row = {
        "B365H": "2.00",
        "B365CH": "1.80",
        "B365A": "4.00",
        "B365CA": "3.50",
        "B365>2.5": "2.10",
        "B365C>2.5": "2.00",
    }
    assert provider._odds(row) == {"MS1": 2.00, "MS2": 4.00, "O25": 2.10}
