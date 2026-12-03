"""Takim formu, ev/deplasman performansi, dinlenme ve Elo tabanli model."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable

from ..config import ModelConfig
from ..utils import normalize_team, season_code
from .elo import EloRatings
from .poisson import market_probs, most_likely_score, score_matrix


@dataclass(frozen=True)
class TeamMatch:
    date: date
    venue: str  # "H" veya "A"
    goals_for: int
    goals_against: int
    opponent: str


@dataclass(frozen=True)
class Prediction:
    league: str
    match_date: date
    home: str
    away: str
    lambda_home: float
    lambda_away: float
    probs: dict[str, float]
    elo_diff: float
    rest_days_home: int | None
    rest_days_away: int | None
    home_match_count: int
    away_match_count: int
    home_venue_count: int
    away_venue_count: int
    home_scored_avg: float | None
    home_conceded_avg: float | None
    away_scored_avg: float | None
    away_conceded_avg: float | None
    form_home: str
    form_away: str
    most_likely_score: tuple[int, int]
    reliable: bool
    reliability_note: str
    ht_share: float = 0.45


class LeagueModel:
    """Tek bir lig icin artimli olarak guncellenen tahmin modeli."""

    def __init__(self, league: str, config: ModelConfig) -> None:
        self.league = league
        self.config = config
        self.elo = EloRatings(
            k=config.elo_k,
            home_advantage=config.elo_home_advantage,
        )
        self.team_matches: dict[str, list[TeamMatch]] = defaultdict(list)
        self.last_match_date: dict[str, date] = {}
        self.all_matches: list[tuple[date, int, int]] = []
        self.current_season: str | None = None
        self.ht_goals: int = 0
        self.ft_goals: int = 0
        self.ht_matches: int = 0

    # ------------------------------------------------------------- guncelleme
    def update(
        self,
        home: str,
        away: str,
        home_goals: int,
        away_goals: int,
        match_date: date,
        home_goals_ht: int | None = None,
        away_goals_ht: int | None = None,
    ) -> None:
        code = season_code(match_date)
        if self.current_season is not None and code != self.current_season:
            self.elo.regress_to_mean(self.config.season_regression)
        self.current_season = code

        self.team_matches[home].append(
            TeamMatch(match_date, "H", home_goals, away_goals, away)
        )
        self.team_matches[away].append(
            TeamMatch(match_date, "A", away_goals, home_goals, home)
        )

        # Bellek siniri: form icin son maclar yeterli.
        limit = max(20, self.config.max_form_matches * 3)
        for team in (home, away):
            if len(self.team_matches[team]) > limit:
                self.team_matches[team] = self.team_matches[team][-limit:]

        self.last_match_date[home] = match_date
        self.last_match_date[away] = match_date
        self.all_matches.append((match_date, home_goals, away_goals))
        if (
            home_goals_ht is not None
            and away_goals_ht is not None
            and 0 <= int(home_goals_ht) <= home_goals
            and 0 <= int(away_goals_ht) <= away_goals
        ):
            self.ht_goals += int(home_goals_ht) + int(away_goals_ht)
            self.ft_goals += home_goals + away_goals
            self.ht_matches += 1
        self.elo.update(home, away, home_goals, away_goals)

    def half_share(self) -> float:
        """1. yari gol payini lig verisinden shrinkage ile tahmin eder."""
        if self.ht_matches <= 0 or self.ft_goals <= 0:
            return 0.45
        raw = self.ht_goals / self.ft_goals
        weight = self.ht_matches / (self.ht_matches + max(1.0, self.config.half_shrinkage_k))
        return min(0.60, max(0.30, 0.45 + (raw - 0.45) * weight))

    # ---------------------------------------------------------------- yardimci
    def _weighted_venue_stats(
        self,
        team: str,
        venue: str,
        match_date: date,
    ) -> tuple[int, float, float]:
        matches = [
            match
            for match in self.team_matches.get(team, [])
            if match.venue == venue and match.date < match_date
        ]
        matches.sort(key=lambda item: item.date, reverse=True)
        matches = matches[: self.config.max_form_matches]
        if not matches:
            return 0, 0.0, 0.0

        weight_sum = 0.0
        goals_for = 0.0
        goals_against = 0.0
        half_life = max(1.0, self.config.form_half_life_days)
        for match in matches:
            age_days = max(0, (match_date - match.date).days)
            weight = 0.5 ** (age_days / half_life)
            weight_sum += weight
            goals_for += weight * match.goals_for
            goals_against += weight * match.goals_against

        if weight_sum <= 0:
            return 0, 0.0, 0.0
        return len(matches), goals_for / weight_sum, goals_against / weight_sum

    def _league_averages(self, match_date: date) -> tuple[float, float, int]:
        matches = [
            (match_date_value, home_goals, away_goals)
            for match_date_value, home_goals, away_goals in self.all_matches
            if match_date_value < match_date
        ]
        if not matches:
            return 1.35, 1.15, 0

        weight_sum = 0.0
        home_goals_sum = 0.0
        away_goals_sum = 0.0
        half_life = max(1.0, self.config.league_avg_half_life_days)
        for match_date_value, home_goals, away_goals in matches:
            age_days = max(0, (match_date - match_date_value).days)
            weight = 0.5 ** (age_days / half_life)
            weight_sum += weight
            home_goals_sum += weight * home_goals
            away_goals_sum += weight * away_goals

        if weight_sum <= 0:
            return 1.35, 1.15, len(matches)

        home_average = min(2.8, max(0.6, home_goals_sum / weight_sum))
        away_average = min(2.8, max(0.6, away_goals_sum / weight_sum))
        return home_average, away_average, len(matches)

    def _form_string(self, team: str, match_date: date, count: int = 5) -> str:
        matches = [
            match
            for match in self.team_matches.get(team, [])
            if match.date < match_date
        ]
        matches.sort(key=lambda item: item.date, reverse=True)
        results: list[str] = []
        for match in matches[:count]:
            if match.goals_for > match.goals_against:
                results.append("G")
            elif match.goals_for == match.goals_against:
                results.append("B")
            else:
                results.append("M")
        return " ".join(results)

    def _rest(self, team: str, match_date: date) -> tuple[float, int | None]:
        last = self.last_match_date.get(team)
        if last is None:
            return 1.0, None
        days = max(0, (match_date - last).days)
        factor = min(
            self.config.rest_factor_max,
            self.config.rest_factor_base + self.config.rest_factor_per_day * days,
        )
        return max(0.5, factor), days

    @staticmethod
    def _shrink(ratio: float, count: int, strength: float) -> float:
        if count <= 0:
            return 1.0
        weight = count / (count + max(0.0, strength))
        return 1.0 + (ratio - 1.0) * weight

    # --------------------------------------------------------------- tahmin
    def predict(self, home: str, away: str, match_date: date) -> Prediction:
        league_home_avg, league_away_avg, league_count = self._league_averages(match_date)
        home_count, home_scored, home_conceded = self._weighted_venue_stats(
            home, "H", match_date
        )
        away_count, away_scored, away_conceded = self._weighted_venue_stats(
            away, "A", match_date
        )

        attack_home = self._shrink(
            (home_scored / league_home_avg) if home_count > 0 else 1.0,
            home_count,
            self.config.shrinkage_k,
        )
        defense_away = self._shrink(
            (away_conceded / league_home_avg) if away_count > 0 else 1.0,
            away_count,
            self.config.shrinkage_k,
        )
        attack_away = self._shrink(
            (away_scored / league_away_avg) if away_count > 0 else 1.0,
            away_count,
            self.config.shrinkage_k,
        )
        defense_home = self._shrink(
            (home_conceded / league_away_avg) if home_count > 0 else 1.0,
            home_count,
            self.config.shrinkage_k,
        )

        lambda_home = league_home_avg * attack_home * defense_away
        lambda_away = league_away_avg * attack_away * defense_home

        rest_factor_home, rest_days_home = self._rest(home, match_date)
        rest_factor_away, rest_days_away = self._rest(away, match_date)
        lambda_home *= rest_factor_home
        lambda_away *= rest_factor_away

        elo_diff = self.elo.get(home) - self.elo.get(away)
        elo_multiplier = math.exp(self.config.elo_goal_weight * elo_diff)
        elo_multiplier = min(
            self.config.elo_mult_max,
            max(self.config.elo_mult_min, elo_multiplier),
        )
        lambda_home *= elo_multiplier
        lambda_away /= elo_multiplier

        lambda_home = min(self.config.lambda_max, max(self.config.lambda_min, lambda_home))
        lambda_away = min(self.config.lambda_max, max(self.config.lambda_min, lambda_away))

        matrix = score_matrix(
            lambda_home,
            lambda_away,
            rho=self.config.rho,
            max_goals=self.config.max_goals,
        )
        ht_share = self.half_share()
        probabilities = market_probs(
            matrix,
            ht_share=ht_share,
            lambda_home=lambda_home,
            lambda_away=lambda_away,
            rho=self.config.rho,
            max_goals=self.config.max_goals,
        )

        home_total = len(self.team_matches.get(home, []))
        away_total = len(self.team_matches.get(away, []))
        notes: list[str] = []
        if league_count < 20:
            notes.append("lig ortalama verisi yetersiz")
        if home_total < self.config.min_team_matches:
            notes.append(f"ev sahibi yeterli mac verisi yok ({home_total})")
        if away_total < self.config.min_team_matches:
            notes.append(f"deplasman yeterli mac verisi yok ({away_total})")
        if home_count < 1:
            notes.append("ev sahibinin ev maci verisi yok")
        if away_count < 1:
            notes.append("deplasmanin deplasman maci verisi yok")

        return Prediction(
            league=self.league,
            match_date=match_date,
            home=home,
            away=away,
            lambda_home=lambda_home,
            lambda_away=lambda_away,
            probs=probabilities,
            elo_diff=elo_diff,
            rest_days_home=rest_days_home,
            rest_days_away=rest_days_away,
            home_match_count=home_total,
            away_match_count=away_total,
            home_venue_count=home_count,
            away_venue_count=away_count,
            home_scored_avg=home_scored if home_count else None,
            home_conceded_avg=home_conceded if home_count else None,
            away_scored_avg=away_scored if away_count else None,
            away_conceded_avg=away_conceded if away_count else None,
            form_home=self._form_string(home, match_date),
            form_away=self._form_string(away, match_date),
            most_likely_score=most_likely_score(matrix),
            reliable=not notes,
            reliability_note="; ".join(notes),
            ht_share=ht_share,
        )


def update_models(
    models: dict[str, LeagueModel],
    records: Iterable[MatchRecord],
    config: ModelConfig,
    seen: set[tuple[str, date, str, str]] | None = None,
) -> set[tuple[str, date, str, str]]:
    """Mevcut modelleri yeni maclarla artimli gunceller; gorulenleri atlar."""
    seen = seen if seen is not None else set()
    for match in records:
        key = (
            match.league,
            match.date,
            normalize_team(match.home),
            normalize_team(match.away),
        )
        if key in seen:
            continue
        model = models.get(match.league)
        if model is None:
            model = LeagueModel(match.league, config)
            models[match.league] = model
        model.update(
            match.home,
            match.away,
            match.home_goals,
            match.away_goals,
            match.date,
            getattr(match, "home_goals_ht", None),
            getattr(match, "away_goals_ht", None),
        )
        seen.add(key)
    return seen


def build_models(
    records: Iterable[MatchRecord],
    config: ModelConfig,
) -> dict[str, LeagueModel]:
    """Tamamlanmis maclardan lig bazli modelleri kronolojik olarak kurar."""
    grouped: dict[str, list] = defaultdict(list)
    for record in records:
        grouped[record.league].append(record)

    models: dict[str, LeagueModel] = {}
    for league, matches in grouped.items():
        model = LeagueModel(league, config)
        for match in sorted(matches, key=lambda item: item.date):
            model.update(
                match.home,
                match.away,
                match.home_goals,
                match.away_goals,
                match.date,
                getattr(match, "home_goals_ht", None),
                getattr(match, "away_goals_ht", None),
            )
        models[league] = model
    return models
