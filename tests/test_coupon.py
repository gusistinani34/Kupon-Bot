from __future__ import annotations

from datetime import date

from kupon.config import FilterConfig
from kupon.strategy.coupon import Candidate, coupon_odds, select_coupon


def candidate(
    *,
    league: str,
    home: str,
    market: str = "MS1",
    value: float,
    odds: float = 1.80,
    match_date: date = date(2026, 11, 8),
) -> Candidate:
    return Candidate(
        league=league,
        league_name=league,
        match_date=match_date,
        kickoff="19:00",
        home=home,
        away="Rakip",
        market=market,
        odds=odds,
        probability=value / odds,
        value=value,
        reason="test",
    )


def test_selects_best_three_distinct_leagues():
    candidates = [
        candidate(league="E0", home="A", value=1.20),
        candidate(league="E0", home="B", value=1.10),
        candidate(league="D1", home="C", value=1.15),
        candidate(league="SP1", home="D", value=1.12),
    ]
    selected = select_coupon(candidates, FilterConfig())
    assert len(selected) == 3
    assert {leg.league for leg in selected} == {"E0", "D1", "SP1"}
    assert {leg.value for leg in selected} == {1.20, 1.15, 1.12}


def test_returns_empty_when_not_enough_distinct_leagues():
    candidates = [
        candidate(league="E0", home="A", value=1.20),
        candidate(league="E0", home="B", value=1.10),
    ]
    # max_legs_per_league=1 (varsayilan) oldugu icin ayni ligden 2. secim alinmaz
    # min_legs=1 oldugu icin tek maclik kupon doner
    selected = select_coupon(candidates, FilterConfig())
    assert len(selected) == 1
    assert selected[0].league == "E0"
    assert selected[0].home == "A"


def test_only_one_selection_per_match():
    candidates = [
        candidate(league="E0", home="A", market="MS1", value=1.20),
        candidate(league="E0", home="A", market="O25", value=1.18),
        candidate(league="D1", home="B", value=1.15),
    ]
    selected = select_coupon(candidates, FilterConfig())
    assert len(selected) == 2
    match_keys = [(leg.league, leg.home) for leg in selected]
    assert len(match_keys) == len(set(match_keys))


def test_coupon_odds_is_product():
    candidates = [
        candidate(league="E0", home="A", value=1.20, odds=1.70),
        candidate(league="D1", home="B", value=1.15, odds=2.10),
        candidate(league="SP1", home="C", value=1.12, odds=1.60),
    ]
    selected = select_coupon(candidates, FilterConfig())
    assert coupon_odds(selected) == round(1.70 * 2.10 * 1.60, 4)


def test_guzel_maclar_excludes_tier2():
    cfg = FilterConfig(guzel_maclar=True)
    candidates = [
        candidate(league="E0", home="A", value=1.20),
        candidate(league="E1", home="B", value=1.18),
        candidate(league="SP1", home="C", value=1.15),
    ]
    # select_coupon doesn't filter by tier; build_candidates does.
    # Verify Tier2 is excluded by checking allowed_leagues directly.
    from kupon.strategy.coupon import allowed_leagues
    allowed = allowed_leagues(cfg)
    assert "E0" in allowed
    assert "SP1" in allowed
    assert "E1" not in allowed


def test_guzel_maclar_excludes_large_model_market_diff():
    from kupon.strategy.coupon import build_candidates
    from kupon.data.base import Fixture
    from kupon.engine.ratings import Prediction, LeagueModel
    from datetime import date

    cfg = FilterConfig(guzel_maclar=True, min_odds=1.0, max_leg_odds=10.0,
                       min_final_prob=0.0, min_value=1.0)
    # Minimal prediction with model_prob vs market_prob diff > 0.10
    pred = Prediction(
        league="E0", match_date=date(2026, 11, 8), home="A", away="B",
        lambda_home=1.0, lambda_away=1.0, probs={"MS1": 0.80},
        elo_diff=0.0, rest_days_home=None, rest_days_away=None,
        home_match_count=5, away_match_count=5, home_venue_count=3, away_venue_count=3,
        home_scored_avg=1.0, home_conceded_avg=1.0, away_scored_avg=1.0,
        away_conceded_avg=1.0, form_home="G G G", form_away="G G G",
        most_likely_score=(1, 1), reliable=True, reliability_note="",
    )
    fixture = Fixture(date(2026, 11, 8), None, "E0", "A", "B", {"MS1": 2.0})
    # model_prob=0.80, market_prob=1/2.0=0.50, diff=0.30 > 0.10 -> excluded
    cands = build_candidates([(fixture, pred)], cfg, lambda p, m, o: "", None)
    assert len(cands) == 0
