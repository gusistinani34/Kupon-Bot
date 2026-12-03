from __future__ import annotations

import pytest

from kupon.engine.poisson import market_probs, most_likely_score, score_matrix


def test_score_matrix_is_normalized():
    matrix = score_matrix(1.5, 1.1, rho=-0.08, max_goals=10)
    assert len(matrix) == 11
    assert sum(sum(row) for row in matrix) == pytest.approx(1.0)


def test_1x2_probabilities_sum_to_one():
    probabilities = market_probs(score_matrix(1.4, 1.2))
    total = probabilities["MS1"] + probabilities["DRAW"] + probabilities["MS2"]
    assert total == pytest.approx(1.0)


def test_market_probabilities_are_valid():
    probabilities = market_probs(score_matrix(1.3, 1.1))
    for market in ("MS1", "MS2", "KG", "O25", "H15", "A15"):
        assert 0.0 <= probabilities[market] <= 1.0


def test_kg_formula_matches_matrix():
    matrix = score_matrix(1.3, 1.3)
    probabilities = market_probs(matrix)
    home_zero = sum(matrix[0])
    away_zero = sum(row[0] for row in matrix)
    both_zero = matrix[0][0]
    expected = 1.0 - home_zero - away_zero + both_zero
    assert probabilities["KG"] == pytest.approx(expected)


def test_higher_lambdas_increase_over_25():
    low = market_probs(score_matrix(0.8, 0.8))["O25"]
    high = market_probs(score_matrix(2.0, 2.0))["O25"]
    assert high > low


def test_most_likely_score_favors_stronger_home_side():
    score = most_likely_score(score_matrix(2.2, 0.6))
    assert score[0] > score[1]


def test_home_and_away_over_15_are_complements_of_clean_sheets():
    matrix = score_matrix(1.4, 1.1)
    probabilities = market_probs(matrix)
    home_under_15 = sum(matrix[0]) + sum(matrix[1])
    away_under_15 = sum(row[0] + row[1] for row in matrix)
    assert probabilities["H15"] == pytest.approx(1.0 - home_under_15)
    assert probabilities["A15"] == pytest.approx(1.0 - away_under_15)
