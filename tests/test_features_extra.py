from __future__ import annotations

from types import SimpleNamespace

from kupon.calibration import blocked_markets, load_calibration, save_calibration
from kupon.config import OddsConfig
from kupon.markets import market_won
from kupon.odds import estimate_odds
from kupon.teams import canonical_team, teams_match


def test_aliases_resolve_to_same_canonical_team():
    assert canonical_team("Man United") == canonical_team("Manchester United")
    assert canonical_team("PSG") == canonical_team("Paris Saint-Germain")
    matched, score = teams_match("Man Utd", "Manchester United")
    assert matched is True
    assert score == 100.0


def test_weak_similarity_is_not_auto_accepted():
    matched, score = teams_match("United", "Manchester United")
    assert matched is False
    assert score < 92.0


def test_calibration_roundtrip_and_blocking(tmp_path):
    entries = {
        "MS1": {"n": 120, "ece": 0.20},
        "O25": {"n": 120, "ece": 0.04},
        "KG": {"n": 5, "ece": 0.50},
    }
    save_calibration(tmp_path, entries)

    loaded = load_calibration(tmp_path)
    assert set(loaded) == {"MS1", "O25", "KG"}
    assert loaded["MS1"]["ece"] == 0.20

    blocked = blocked_markets(tmp_path, min_ece=0.08, min_samples=20)
    assert blocked == {"MS1"}


def test_blocked_markets_empty_when_file_missing(tmp_path):
    assert load_calibration(tmp_path) == {}
    assert blocked_markets(tmp_path, min_ece=0.08) == set()


def test_estimate_odds_applies_margin_and_cap():
    config = OddsConfig(margin_single=0.06, margin_combo=0.10, max_estimated_odds=8.0)
    prediction = SimpleNamespace(
        probs={
            "MS1": 0.5,
            "O25": 0.25,
            "MS1_KG": 0.20,
            "LOW": 0.05,
            "ZERO": 0.0,
            "ONE": 1.0,
        }
    )

    assert estimate_odds(prediction, "MS1", config) == 1.89
    assert estimate_odds(prediction, "O25", config) == 3.77
    assert estimate_odds(prediction, "MS1_KG", config) == 4.55
    assert estimate_odds(prediction, "LOW", config) == 8.0
    assert estimate_odds(prediction, "ZERO", config) is None
    assert estimate_odds(prediction, "ONE", config) is None
    assert estimate_odds(prediction, "UNKNOWN", config) is None


def test_market_won_final_and_half_time():
    assert market_won("MS1", 2, 1) is True
    assert market_won("MSX", 1, 1) is True
    assert market_won("O25", 2, 1) is True
    assert market_won("U25", 2, 1) is False
    assert market_won("KG", 1, 1) is True
    assert market_won("H15", 1, 0) is False
    assert market_won("HT_O05", 1, 0) is None
    assert market_won("HT_O05", 1, 0, 1, 0) is True
    assert market_won("HT_U05", 1, 0, 1, 0) is False
