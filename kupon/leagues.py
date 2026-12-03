"""football-data.co.uk lig kodlari ve Turkce adlari."""

from __future__ import annotations

LEAGUE_NAMES: dict[str, str] = {
    "E0": "İngiltere Premier Lig",
    "E1": "İngiltere Championship",
    "E2": "İngiltere League One",
    "E3": "İngiltere League Two",
    "EC": "İngiltere Conference",
    "SC0": "İskoçya Premiership",
    "SC1": "İskoçya Championship",
    "D1": "Almanya Bundesliga",
    "D2": "Almanya 2. Bundesliga",
    "I1": "İtalya Serie A",
    "I2": "İtalya Serie B",
    "SP1": "İspanya La Liga",
    "SP2": "İspanya Segunda",
    "F1": "Fransa Ligue 1",
    "F2": "Fransa Ligue 2",
    "N1": "Hollanda Eredivisie",
    "B1": "Belçika Pro Lig",
    "P1": "Portekiz Primeira Liga",
    "T1": "Türkiye Süper Lig",
    "G1": "Yunanistan Süper Lig",
    # football-data.co.uk ekstra lig dosyalari (ARG/BRA gecmis sonuc olarak
    # mevcut; SAU bu ucretsiz kaynakta yok).
    "ARG": "Arjantin Primera Division",
    "BRA": "Brezilya Serie A",
    "AUT": "Avusturya Bundesliga",
    "DNK": "Danimarka Superliga",
    "POL": "Polonya Ekstraklasa",
    "ROU": "Romanya Liga I",
    "SWE": "Isvec Allsvenskan",
    "SWZ": "Isvicre Super League",
    "USA": "ABD MLS",
    "SAU": "Suudi Arabistan Pro Lig",
}


# Kullanicinin oncelikli olarak gorunmesini istedigi ligler. Arayuzde
# "veri kapsami" bolumunde gösterilir.
FEATURED_LEAGUES: tuple[str, ...] = (
    "E0",
    "E1",
    "D1",
    "D2",
    "I1",
    "I2",
    "F1",
    "F2",
    "N1",
    "P1",
    "T1",
    "ARG",
    "BRA",
    "SAU",
)


def league_name(code: str) -> str:
    """Lig kodunu okunabilir ada cevirir."""
    return LEAGUE_NAMES.get(code, code)
