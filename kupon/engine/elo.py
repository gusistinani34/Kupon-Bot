"""Basit ve deterministik Elo derecelendirmesi."""

from __future__ import annotations


class EloRatings:
    def __init__(
        self,
        *,
        base: float = 1500.0,
        k: float = 20.0,
        home_advantage: float = 60.0,
    ) -> None:
        self.base = float(base)
        self.k = float(k)
        self.home_advantage = float(home_advantage)
        self.ratings: dict[str, float] = {}

    def get(self, team: str) -> float:
        return float(self.ratings.get(team, self.base))

    def expected_home(self, home: str, away: str) -> float:
        difference = self.get(home) + self.home_advantage - self.get(away)
        return 1.0 / (1.0 + 10.0 ** (-difference / 400.0))

    def update(self, home: str, away: str, home_goals: int, away_goals: int) -> None:
        expected = self.expected_home(home, away)
        if home_goals > away_goals:
            actual = 1.0
        elif home_goals == away_goals:
            actual = 0.5
        else:
            actual = 0.0

        goal_difference = abs(home_goals - away_goals)
        if goal_difference <= 1:
            multiplier = 1.0
        elif goal_difference == 2:
            multiplier = 1.5
        else:
            multiplier = (11.0 + goal_difference) / 8.0

        delta = self.k * multiplier * (actual - expected)
        self.ratings[home] = self.get(home) + delta
        self.ratings[away] = self.get(away) - delta

    def regress_to_mean(self, factor: float) -> None:
        """Sezon gecisinde asiri ratingleri ortalamaya ceker."""
        factor = max(0.0, min(1.0, float(factor)))
        for team, rating in list(self.ratings.items()):
            self.ratings[team] = rating + factor * (self.base - rating)
