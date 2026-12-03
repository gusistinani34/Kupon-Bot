from __future__ import annotations

import pytest

from kupon.strategy.filters import expected_return, passes_min_odds, passes_value


def test_min_odds_boundary():
    assert passes_min_odds(1.50, 1.50) is True
    assert passes_min_odds(1.49, 1.50) is False
    assert passes_min_odds(None, 1.50) is False


def test_value_boundary():
    assert expected_return(0.70, 1.50) == pytest.approx(1.05)
    assert passes_value(0.70, 1.50, 1.05) is True
    assert passes_value(0.69, 1.50, 1.05) is False


def test_value_filter_uses_product_not_probability_alone():
    assert passes_value(0.90, 1.10, 1.05) is False
    assert passes_value(0.60, 2.00, 1.05) is True
