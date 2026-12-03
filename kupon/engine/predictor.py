"""Mac tahminlerini ve secim gerekcelerini uretir."""

from __future__ import annotations

from ..data.base import Fixture
from ..leagues import league_name
from ..markets import MARKET_LABELS
from .ratings import LeagueModel, Prediction


class Predictor:
    def __init__(self, models: dict[str, LeagueModel]) -> None:
        self.models = models

    def predict(self, fixture: Fixture) -> Prediction | None:
        model = self.models.get(fixture.league)
        if model is None:
            return None
        return model.predict(fixture.home, fixture.away, fixture.date)

    @staticmethod
    def reason(prediction: Prediction, market: str, odds: float) -> str:
        probability = prediction.probs[market]
        expected = probability * odds
        rest_home = (
            f"{prediction.rest_days_home}g" if prediction.rest_days_home is not None else "-"
        )
        rest_away = (
            f"{prediction.rest_days_away}g" if prediction.rest_days_away is not None else "-"
        )
        home_scored = (
            f"{prediction.home_scored_avg:.2f}" if prediction.home_scored_avg is not None else "-"
        )
        home_conceded = (
            f"{prediction.home_conceded_avg:.2f}" if prediction.home_conceded_avg is not None else "-"
        )
        away_scored = (
            f"{prediction.away_scored_avg:.2f}" if prediction.away_scored_avg is not None else "-"
        )
        away_conceded = (
            f"{prediction.away_conceded_avg:.2f}" if prediction.away_conceded_avg is not None else "-"
        )
        likely_home, likely_away = prediction.most_likely_score

        return (
            f"{MARKET_LABELS.get(market, market)}: model olasiligi %{probability * 100:.1f}, "
            f"oran {odds:.2f}, beklenen getiri {expected:.3f} "
            f"(edge {expected - 1:+.1%}). "
            f"Beklenen gol {prediction.lambda_home:.2f}-{prediction.lambda_away:.2f}; "
            f"en olasi skor {likely_home}-{likely_away}. "
            f"Form (son 5): ev [{prediction.form_home or '-'}] / dep [{prediction.form_away or '-'}]. "
            f"Elo farki {prediction.elo_diff:+.0f}; dinlenme ev {rest_home} / dep {rest_away}. "
            f"Ev sahibi evinde {home_scored} gol atip {home_conceded} yiyor; "
            f"deplasman deplasmanda {away_scored} atip {away_conceded} yiyor."
        )

    @staticmethod
    def league_label(code: str) -> str:
        return league_name(code)
