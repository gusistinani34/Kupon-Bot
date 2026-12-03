"""Desteklenen bahis piyasalari, Turkce etiketleri ve sonuc hesaplari.

Piyasalar tek bir ortak Dixon-Coles skor matrisinden (ve yari modelinden)
turetilir. Korele kombinelerde olasiliklar carpilmaz; ortak matristen
hesaplanir.

Not: `MARKETS` eski surumlerle uyumluluk icin korunan 6 temel piyasadir.
Otomatik kupon varsayilan olarak yalnizca gercek orani olan piyasalari
kullanir; genis piyasa listesi `ALL_MARKETS` altindadir.
"""

from __future__ import annotations

# Eski surumle uyumlu temel piyasalar (DB testleri ve backtest bunu kullanir).
MARKETS: tuple[str, ...] = (
    # --- Ana sonuclar (1X2) ---
    "MS1", "MSX", "MS2",
    "DC1X", "DC12", "DCX2",
    # --- Alt/Üst (toplam gol) ---
    "O05", "U05",
    "O15", "U15",
    "O25", "U25",
    "O35", "U35",
    "O45", "U45",
    # --- Karşılıklı Gol ---
    "KG", "KG_YOK",
    # --- Çifte şans + Alt/Üst kombinasyonları ---
    "DC1X_O15", "DC1X_O25", "DC12_O25", "DCX2_U25",
    # --- İçecek / Tek takım toplamları (Ev) ---
    "H05", "H15", "H25", "H35",
    "H05U", "H15U", "H25U", "H35U",
    # --- İçecek / Tek takım toplamları (Dep) ---
    "A05", "A15", "A25", "A35",
    "A05U", "A15U", "A25U", "A35U",
    # --- Maç sonucu + KG kombinasyonları ---
    "MS1_KG", "MS2_KG", "MSX_KG",
    "MS1_O25", "MS2_O25", "MSX_O25",
    "O25_KG", "U25_KG",
    # --- İlk yarı sonuçları ---
    "HT_O05", "HT_U05", "HT_O15", "HT_U15",
    "HT_1", "HT_X", "HT_2",
    "HT_DC1X", "HT_DC12", "HT_DCX2",
    # --- İkinci yarı sonuçları ---
    "SH_O05", "SH_U05", "SH_O15", "SH_U15",
    "SH_1", "SH_X", "SH_2",
    "SH_DC1X", "SH_DC12", "SH_DCX2",
    # --- İki yarıda da ---
    "BOTH_O15", "BOTH_U15",
    "H_BOTH_SCORE", "A_BOTH_SCORE",
    # --- HT/FT (İY / MS) ---
    "HTFT_11", "HTFT_1X", "HTFT_12",
    "HTFT_X1", "HTFT_XX", "HTFT_X2",
    "HTFT_21", "HTFT_2X", "HTFT_22",
    # --- Toplam gol aralıkları ---
    "TG_0_1", "TG_2_3", "TG_4_5", "TG_6P",
    # --- Gol sayısı tek/çift ---
    "GOAL_EVEN", "GOAL_ODD",
)

# football-data.co.uk ucretsiz CSV'de gercek orani bulunan piyasalar.
ODDS_MARKETS: tuple[str, ...] = ("MS1", "MSX", "MS2", "O25", "U25")

MARKET_LABELS: dict[str, str] = {
    "MS1": "MS1 (Ev Sahibi Kazanır)",
    "MSX": "MSX (Beraberlik)",
    "MS2": "MS2 (Deplasman Kazanır)",
    "DC1X": "Çifte Şans 1X",
    "DC12": "Çifte Şans 12",
    "DCX2": "Çifte Şans X2",
    "KG": "KG Var (Karşılıklı Gol)",
    "KG_YOK": "KG Yok",
    "O15": "Toplam 1.5 Üst",
    "O25": "Toplam 2.5 Üst",
    "O35": "Toplam 3.5 Üst",
    "U15": "Toplam 1.5 Alt",
    "U25": "Toplam 2.5 Alt",
    "U35": "Toplam 3.5 Alt",
    "TG_0_1": "Toplam Gol 0-1",
    "TG_2_3": "Toplam Gol 2-3",
    "TG_4_5": "Toplam Gol 4-5",
    "TG_6P": "Toplam Gol 6+",
    "H05": "Ev Sahibi 0.5 Üst",
    "H15": "Ev Sahibi 1.5 Üst",
    "H05U": "Ev Sahibi 0.5 Alt",
    "H15U": "Ev Sahibi 1.5 Alt",
    "A05": "Deplasman 0.5 Üst",
    "A15": "Deplasman 1.5 Üst",
    "A05U": "Deplasman 0.5 Alt",
    "A15U": "Deplasman 1.5 Alt",
    "MS1_KG": "MS1 & KG Var",
    "MS2_KG": "MS2 & KG Var",
    "O25_KG": "2.5 Üst & KG Var",
    "U25_KG": "2.5 Alt & KG Yok",
    "MS1_O25": "MS1 & 2.5 Üst",
    "MS2_O25": "MS2 & 2.5 Üst",
    "DC1X_O15": "1X & 1.5 Üst",
    "DC1X_O25": "1X & 2.5 Üst",
    "DC12_O25": "12 & 2.5 Üst",
    "DCX2_U25": "X2 & 2.5 Alt",
    "HT_O05": "1. Yarı 0.5 Üst",
    "HT_U05": "1. Yarı 0.5 Alt",
    "HT_O15": "1. Yarı 1.5 Üst",
    "HT_U15": "1. Yarı 1.5 Alt",
    "SH_O05": "2. Yarı 0.5 Üst",
    "SH_U05": "2. Yarı 0.5 Alt",
    "SH_O15": "2. Yarı 1.5 Üst",
    "SH_U15": "2. Yarı 1.5 Alt",
    "BOTH_O15": "İki Yarıda da 1.5 Üst",
    "BOTH_U15": "İki Yarıda da 1.5 Alt",
    "H_BOTH_SCORE": "Ev Sahibi İki Yarıda da Gol Atar",
    "A_BOTH_SCORE": "Deplasman İki Yarıda da Gol Atar",
    "HTFT_11": "İY/MS 1/1",
    "HTFT_1X": "İY/MS 1/X",
    "HTFT_12": "İY/MS 1/2",
    "HTFT_X1": "İY/MS X/1",
    "HTFT_XX": "İY/MS X/X",
    "HTFT_X2": "İY/MS X/2",
    "HTFT_21": "İY/MS 2/1",
    "HTFT_2X": "İY/MS 2/X",
    "HTFT_22": "İY/MS 2/2",
    "PEN": "Penaltı Olur (deneysel / veri yok)",
    # --- Alt/Üst etiketleri ---
    "O05": "Toplam 0.5 Üst",
    "U05": "Toplam 0.5 Alt",
    "O15": "Toplam 1.5 Üst",
    "U15": "Toplam 1.5 Alt",
    "O35": "Toplam 3.5 Üst",
    "U35": "Toplam 3.5 Alt",
    "O45": "Toplam 4.5 Üst",
    "U45": "Toplam 4.5 Alt",
    # --- Takım toplamları (Ev) ---
    "H05": "Ev 0.5 Üst",
    "H15": "Ev 1.5 Üst",
    "H25": "Ev 2.5 Üst",
    "H35": "Ev 3.5 Üst",
    "H05U": "Ev 0.5 Alt",
    "H15U": "Ev 1.5 Alt",
    "H25U": "Ev 2.5 Alt",
    "H35U": "Ev 3.5 Alt",
    # --- Takım toplamları (Dep) ---
    "A05": "Dep 0.5 Üst",
    "A15": "Dep 1.5 Üst",
    "A25": "Dep 2.5 Üst",
    "A35": "Dep 3.5 Üst",
    "A05U": "Dep 0.5 Alt",
    "A15U": "Dep 1.5 Alt",
    "A25U": "Dep 2.5 Alt",
    "A35U": "Dep 3.5 Alt",
    # --- İçecek kombinasyonları ---
    "MS1_KG": "MS1 & KG Var",
    "MS2_KG": "MS2 & KG Var",
    "MSX_KG": "Beraberlik & KG Var",
    "MS1_O25": "MS1 & 2.5 Üst",
    "MS2_O25": "MS2 & 2.5 Üst",
    "MSX_O25": "Beraberlik & 2.5 Üst",
    "O25_KG": "2.5 Üst & KG Var",
    "U25_KG": "2.5 Alt & KG Yok",
    # --- İlk yarı ---
    "HT_1": "1. Yarı 1",
    "HT_X": "1. Yarı X",
    "HT_2": "1. Yarı 2",
    "HT_DC1X": "1. Yarı 1X",
    "HT_DC12": "1. Yarı 12",
    "HT_DCX2": "1. Yarı X2",
    # --- İkinci yarı ---
    "SH_1": "2. Yarı 1",
    "SH_X": "2. Yarı X",
    "SH_2": "2. Yarı 2",
    "SH_DC1X": "2. Yarı 1X",
    "SH_DC12": "2. Yarı 12",
    "SH_DCX2": "2. Yarı X2",
    # --- Gol aralıkları ---
    "TG_0_1": "Toplam Gol 0-1",
    "TG_2_3": "Toplam Gol 2-3",
    "TG_4_5": "Toplam Gol 4-5",
    "TG_6P": "Toplam Gol 6+",
    # --- Tek/Çift ---
    "GOAL_EVEN": "Toplam Gol Çift",
    "GOAL_ODD": "Toplam Gol Tek",
}

ALL_MARKETS: tuple[str, ...] = tuple(MARKET_LABELS)

# Kombine piyasalarda marj daha yuksektir.
COMBO_MARKETS: frozenset[str] = frozenset(
    {
        "MS1_KG",
        "MS2_KG",
        "MSX_KG",
        "MS1_O25",
        "MS2_O25",
        "MSX_O25",
        "O25_KG",
        "U25_KG",
        "DC1X_O15",
        "DC1X_O25",
        "DC12_O25",
        "DCX2_U25",
        "BOTH_O15",
        "BOTH_U15",
        "H_BOTH_SCORE",
        "A_BOTH_SCORE",
        "HTFT_11",
        "HTFT_1X",
        "HTFT_12",
        "HTFT_X1",
        "HTFT_XX",
        "HTFT_X2",
        "HTFT_21",
        "HTFT_2X",
        "HTFT_22",
    }
)

HTFT_MARKETS: tuple[str, ...] = (
    "HTFT_11",
    "HTFT_1X",
    "HTFT_12",
    "HTFT_X1",
    "HTFT_XX",
    "HTFT_X2",
    "HTFT_21",
    "HTFT_2X",
    "HTFT_22",
)

HTFT_CODES: dict[str, tuple[str, str]] = {
    "HTFT_11": ("1", "1"),
    "HTFT_1X": ("1", "X"),
    "HTFT_12": ("1", "2"),
    "HTFT_X1": ("X", "1"),
    "HTFT_XX": ("X", "X"),
    "HTFT_X2": ("X", "2"),
    "HTFT_21": ("2", "1"),
    "HTFT_2X": ("2", "X"),
    "HTFT_22": ("2", "2"),
}

# Yari skoru gerektiren piyasalar. Kaynakta HTHG/HTAG yoksa sonuc bilinmez.
HALF_MARKETS: frozenset[str] = frozenset(
    {
        "HT_O05",
        "HT_U05",
        "HT_O15",
        "HT_U15",
        "SH_O05",
        "SH_U05",
        "SH_O15",
        "SH_U15",
        "BOTH_O15",
        "BOTH_U15",
        "H_BOTH_SCORE",
        "A_BOTH_SCORE",
        "HT_1",
        "HT_X",
        "HT_2",
        "HT_DC1X",
        "HT_DC12",
        "HT_DCX2",
        "SH_1",
        "SH_X",
        "SH_2",
        "SH_DC1X",
        "SH_DC12",
        "SH_DCX2",
        *HTFT_MARKETS,
    }
)

EXPERIMENTAL_MARKETS: frozenset[str] = frozenset({"PEN"})


def _outcome(home_goals: int, away_goals: int) -> str:
    if home_goals > away_goals:
        return "1"
    if home_goals == away_goals:
        return "X"
    return "2"


def market_won(
    market: str,
    home_goals: int,
    away_goals: int,
    home_goals_ht: int | None = None,
    away_goals_ht: int | None = None,
) -> bool | None:
    """Piyasa final skoruna gore tuttu mu?

    Yari skoru gerektiren piyasalarda yari skoru yoksa `None` doner; cagiran
    taraf bunu "sonuc hesaplanamadi" olarak ele almalidir. Bilinmeyen/veri
    gerektiren piyasalarda da `None` doner.
    """
    total = home_goals + away_goals

    if market == "MS1":
        return home_goals > away_goals
    if market == "MSX":
        return home_goals == away_goals
    if market == "MS2":
        return away_goals > home_goals
    if market == "DC1X":
        return home_goals >= away_goals
    if market == "DC12":
        return home_goals != away_goals
    if market == "DCX2":
        return away_goals >= home_goals
    if market == "KG":
        return home_goals > 0 and away_goals > 0
    if market == "KG_YOK":
        return home_goals == 0 or away_goals == 0
    if market == "O15":
        return total >= 2
    if market == "O25":
        return total >= 3
    if market == "O35":
        return total >= 4
    if market == "U15":
        return total <= 1
    if market == "U25":
        return total <= 2
    if market == "U35":
        return total <= 3
    if market == "TG_0_1":
        return total <= 1
    if market == "TG_2_3":
        return 2 <= total <= 3
    if market == "TG_4_5":
        return 4 <= total <= 5
    if market == "TG_6P":
        return total >= 6
    if market == "H05":
        return home_goals >= 1
    if market == "H15":
        return home_goals >= 2
    if market == "H05U":
        return home_goals == 0
    if market == "H15U":
        return home_goals <= 1
    if market == "A05":
        return away_goals >= 1
    if market == "A15":
        return away_goals >= 2
    if market == "A05U":
        return away_goals == 0
    if market == "A15U":
        return away_goals <= 1
    if market == "MS1_KG":
        return home_goals > away_goals and home_goals > 0 and away_goals > 0
    if market == "MS2_KG":
        return away_goals > home_goals and home_goals > 0 and away_goals > 0
    if market == "MS1_O25":
        return home_goals > away_goals and total >= 3
    if market == "MS2_O25":
        return away_goals > home_goals and total >= 3
    if market == "MSX_O25":
        return home_goals == away_goals and total >= 3
    if market == "O25_KG":
        return total >= 3 and home_goals > 0 and away_goals > 0
    if market == "U25_KG":
        return total <= 2 and (home_goals == 0 or away_goals == 0)
    if market == "MS1_KG":
        return home_goals > away_goals and home_goals > 0 and away_goals > 0
    if market == "MS2_KG":
        return away_goals > home_goals and home_goals > 0 and away_goals > 0
    if market == "MSX_KG":
        return home_goals == away_goals and home_goals > 0 and away_goals > 0
    if market == "O05":
        return total >= 1
    if market == "U05":
        return total == 0
    if market == "O35":
        return total >= 4
    if market == "U35":
        return total <= 3
    if market == "O45":
        return total >= 5
    if market == "U45":
        return total <= 4
    if market == "H05":
        return home_goals >= 1
    if market == "H15":
        return home_goals >= 2
    if market == "H25":
        return home_goals >= 3
    if market == "H35":
        return home_goals >= 4
    if market == "H05U":
        return home_goals == 0
    if market == "H15U":
        return home_goals <= 1
    if market == "H25U":
        return home_goals <= 2
    if market == "H35U":
        return home_goals <= 3
    if market == "A05":
        return away_goals >= 1
    if market == "A15":
        return away_goals >= 2
    if market == "A25":
        return away_goals >= 3
    if market == "A35":
        return away_goals >= 4
    if market == "A05U":
        return away_goals == 0
    if market == "A15U":
        return away_goals <= 1
    if market == "A25U":
        return away_goals <= 2
    if market == "A35U":
        return away_goals <= 3
    if market == "GOAL_EVEN":
        return total % 2 == 0
    if market == "GOAL_ODD":
        return total % 2 == 1
    if market == "DC1X_O15":
        return home_goals >= away_goals and total >= 2
    if market == "DC1X_O25":
        return home_goals >= away_goals and total >= 3
    if market == "DC12_O25":
        return home_goals != away_goals and total >= 3
    if market == "DCX2_U25":
        return away_goals >= home_goals and total <= 2

    if market in EXPERIMENTAL_MARKETS:
        return None

    if market not in HALF_MARKETS:
        raise ValueError(f"Bilinmeyen piyasa: {market}")

    if home_goals_ht is None or away_goals_ht is None:
        return None
    ht_home = int(home_goals_ht)
    ht_away = int(away_goals_ht)
    if ht_home < 0 or ht_away < 0 or ht_home > home_goals or ht_away > away_goals:
        return None

    ht_total = ht_home + ht_away
    sh_home = home_goals - ht_home
    sh_away = away_goals - ht_away
    sh_total = sh_home + sh_away

    if market == "HT_O05":
        return ht_total >= 1
    if market == "HT_U05":
        return ht_total == 0
    if market == "HT_O15":
        return ht_total >= 2
    if market == "HT_U15":
        return ht_total <= 1
    if market == "HT_1":
        return ht_home > ht_away
    if market == "HT_X":
        return ht_home == ht_away
    if market == "HT_2":
        return ht_away > ht_home
    if market == "HT_DC1X":
        return ht_home >= ht_away
    if market == "HT_DC12":
        return ht_home != ht_away
    if market == "HT_DCX2":
        return ht_away >= ht_home
    if market == "SH_O05":
        return sh_total >= 1
    if market == "SH_U05":
        return sh_total == 0
    if market == "SH_O15":
        return sh_total >= 2
    if market == "SH_U15":
        return sh_total <= 1
    if market == "SH_1":
        return sh_home > sh_away
    if market == "SH_X":
        return sh_home == sh_away
    if market == "SH_2":
        return sh_away > sh_home
    if market == "SH_DC1X":
        return sh_home >= sh_away
    if market == "SH_DC12":
        return sh_home != sh_away
    if market == "SH_DCX2":
        return sh_away >= sh_home
    if market == "SH_O05":
        return sh_total >= 1
    if market == "SH_U05":
        return sh_total == 0
    if market == "SH_O15":
        return sh_total >= 2
    if market == "SH_U15":
        return sh_total <= 1
    if market == "BOTH_O15":
        return ht_total >= 2 and sh_total >= 2
    if market == "BOTH_U15":
        return ht_total <= 1 and sh_total <= 1
    if market == "H_BOTH_SCORE":
        return ht_home >= 1 and sh_home >= 1
    if market == "A_BOTH_SCORE":
        return ht_away >= 1 and sh_away >= 1
    if market in HTFT_CODES:
        ht_code, ft_code = HTFT_CODES[market]
        return _outcome(ht_home, ht_away) == ht_code and _outcome(home_goals, away_goals) == ft_code
    raise ValueError(f"Bilinmeyen piyasa: {market}")


def market_label(market: str) -> str:
    return MARKET_LABELS.get(market, market)
