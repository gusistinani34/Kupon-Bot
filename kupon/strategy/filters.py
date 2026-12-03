"""Sert oran filtresi ve value filtresi (saf fonksiyonlar)."""

from __future__ import annotations

EPSILON = 1e-9


def passes_min_odds(odds: float | None, min_odds: float) -> bool:
    """1.50 altindaki secimler ASLA kupona giremez."""
    if odds is None:
        return False
    return float(odds) >= float(min_odds) - EPSILON


def expected_return(probability: float, odds: float) -> float:
    return float(probability) * float(odds)


def passes_value(probability: float, odds: float, min_value: float) -> bool:
    """model_olasiligi * oran >= min_value sarti."""
    return expected_return(probability, odds) >= float(min_value) - EPSILON
