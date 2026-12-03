"""Gercek oran yokken model olasiligindan tahmini oran uretir.

Tahmini oranlar yalnizca gosterim/manuel kupon icindir. Otomatik kupona
varsayilan olarak girmez ve edge/ROI iddiasi tasimaz.
"""

from __future__ import annotations

from .config import OddsConfig
from .markets import COMBO_MARKETS
from .engine.ratings import Prediction


def estimate_odds(
    prediction: Prediction,
    market: str,
    config: OddsConfig,
) -> float | None:
    probability = prediction.probs.get(market)
    if probability is None or probability <= 0.0 or probability >= 1.0:
        return None
    margin = config.margin_combo if market in COMBO_MARKETS else config.margin_single
    odds = 1.0 / (probability * (1.0 + margin))
    if odds <= 1.0:
        return None
    return round(min(config.max_estimated_odds, odds), 2)
