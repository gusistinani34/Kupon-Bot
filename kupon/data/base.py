"""Saglayici arayuzleri ve veri modelleri.

Sistem API anahtari kullanmaz. Tek somut saglayici football-data.co.uk
uzerinden ucretsiz CSV dosyalari indirir. Ileride baska bir ucretsiz kaynak
eklenmek istenirse ayni arayuz uygulanabilir.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol, Sequence


@dataclass(frozen=True)
class Fixture:
    """Oynanmamis (veya oranlari olan) bir mac."""

    date: date
    time: str | None
    league: str
    home: str
    away: str
    odds: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchRecord:
    """Tamamlanmis bir mac ve kapanis oranlari.

    `status`: finished / live / postponed / cancelled / abandoned.
    `home_goals_ht` / `away_goals_ht`: ilk yari skoru (varsa).
    """

    date: date
    league: str
    home: str
    away: str
    home_goals: int
    away_goals: int
    odds: dict[str, float] = field(default_factory=dict)
    home_goals_ht: int | None = None
    away_goals_ht: int | None = None
    status: str = "finished"


class FootballDataProvider(Protocol):
    """Mac listesi ve sonuc saglayicisi arayuzu."""

    def get_fixtures(self) -> list[Fixture]:
        """Yaklasan maclari oranlariyla birlikte dondurur."""

    def get_results(self, season_codes: Sequence[str]) -> list[MatchRecord]:
        """Verilen sezonlarin tamamlanmis maclarini dondurur."""


class InjuryProvider(Protocol):
    """Sakatlik/ceza verisi arayuzu.

    Ucretsiz ve guvenilir bir kaynak kullanilmadigi icin varsayilan
    uygulama veri dondurmez; model bu faktoru atlar ve loglar.
    """

    @property
    def available(self) -> bool:
        ...

    def describe(self) -> str:
        ...


class NullInjuryProvider:
    """Sakatlik verisi olmadiginda kullanilan bos saglayici."""

    @property
    def available(self) -> bool:
        return False

    def describe(self) -> str:
        return "Sakatlik/ceza verisi yok: bu faktor atlandi (ucretsiz guvenilir kaynak kullanilmiyor)."
