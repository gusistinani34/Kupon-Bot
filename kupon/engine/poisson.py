"""Poisson skor matrisi, Dixon-Coles duzeltmesi ve genis piyasa olasiliklari.

Matrisler numpy ile vektorize edilir. Tum piyasalar ayni ortak skor
matrisinden turetilir; korele kombinelerde olasiliklar carpilmaz.
"""

from __future__ import annotations

import math

import numpy as np

from ..markets import ALL_MARKETS, HTFT_CODES


def poisson_pmf(goals: int, mean: float) -> float:
    return math.exp(-mean) * mean**goals / math.factorial(goals)


def _poisson_vector(mean: float, max_goals: int) -> np.ndarray:
    goals = np.arange(max_goals + 1, dtype=float)
    factorial = np.array([math.factorial(int(g)) for g in goals], dtype=float)
    return np.exp(-mean) * np.power(mean, goals) / factorial


def _tau_matrix(
    lambda_home: float,
    lambda_away: float,
    rho: float,
    max_goals: int,
) -> np.ndarray:
    """Dixon-Coles dusuk skor duzeltmesi (vektorize)."""
    tau = np.ones((max_goals + 1, max_goals + 1), dtype=float)
    if max_goals >= 1:
        tau[0, 0] = 1.0 - lambda_home * lambda_away * rho
        tau[0, 1] = 1.0 + lambda_home * rho
        tau[1, 0] = 1.0 + lambda_away * rho
        tau[1, 1] = 1.0 - rho
    return np.maximum(tau, 0.0)


def score_matrix_np(
    lambda_home: float,
    lambda_away: float,
    *,
    rho: float = -0.08,
    max_goals: int = 10,
) -> np.ndarray:
    """Normalize edilmis skor matrisi (numpy)."""
    home_probs = _poisson_vector(float(lambda_home), max_goals)
    away_probs = _poisson_vector(float(lambda_away), max_goals)
    matrix = np.outer(home_probs, away_probs) * _tau_matrix(
        float(lambda_home), float(lambda_away), float(rho), max_goals
    )
    total = float(matrix.sum())
    if total <= 0:
        raise ValueError("Skor matrisi normalize edilemedi")
    return matrix / total


def score_matrix(
    lambda_home: float,
    lambda_away: float,
    *,
    rho: float = -0.08,
    max_goals: int = 10,
) -> list[list[float]]:
    """Geriye donuk uyumluluk icin liste donduren skor matrisi."""
    return score_matrix_np(
        lambda_home, lambda_away, rho=rho, max_goals=max_goals
    ).tolist()


def _outcome_codes(home: np.ndarray, away: np.ndarray) -> np.ndarray:
    """0=ev, 1=beraberlik, 2=deplasman."""
    return np.where(home > away, 0, np.where(home == away, 1, 2))


def _code_value(code: str) -> int:
    return {"1": 0, "X": 1, "2": 2}[code]


def full_time_probs(matrix: np.ndarray | list[list[float]]) -> dict[str, float]:
    """Yalnizca final skoruna bagli piyasa olasiliklari."""
    mat = np.asarray(matrix, dtype=float)
    n = mat.shape[0]
    home = np.broadcast_to(np.arange(n, dtype=int)[:, None], (n, n))
    away = np.broadcast_to(np.arange(n, dtype=int)[None, :], (n, n))
    total = home + away

    probs: dict[str, float] = {market: 0.0 for market in ALL_MARKETS}
    probs["DRAW"] = float(mat[home == away].sum())

    def mass(mask: np.ndarray) -> float:
        return float(mat[mask].sum())

    probs["MS1"] = mass(home > away)
    probs["MSX"] = probs["DRAW"]
    probs["MS2"] = mass(away > home)
    probs["DC1X"] = mass(home >= away)
    probs["DC12"] = mass(home != away)
    probs["DCX2"] = mass(away >= home)
    probs["KG"] = mass((home > 0) & (away > 0))
    probs["KG_YOK"] = 1.0 - probs["KG"]
    probs["O15"] = mass(total >= 2)
    probs["O25"] = mass(total >= 3)
    probs["O35"] = mass(total >= 4)
    probs["U15"] = mass(total <= 1)
    probs["U25"] = mass(total <= 2)
    probs["U35"] = mass(total <= 3)
    probs["TG_0_1"] = mass(total <= 1)
    probs["TG_2_3"] = mass((total >= 2) & (total <= 3))
    probs["TG_4_5"] = mass((total >= 4) & (total <= 5))
    probs["TG_6P"] = mass(total >= 6)
    probs["H05"] = mass(home >= 1)
    probs["H15"] = mass(home >= 2)
    probs["H05U"] = mass(home == 0)
    probs["H15U"] = mass(home <= 1)
    probs["A05"] = mass(away >= 1)
    probs["A15"] = mass(away >= 2)
    probs["A05U"] = mass(away == 0)
    probs["A15U"] = mass(away <= 1)
    probs["MS1_KG"] = mass((home > away) & (home > 0) & (away > 0))
    probs["MS2_KG"] = mass((away > home) & (home > 0) & (away > 0))
    probs["MS1_O25"] = mass((home > away) & (total >= 3))
    probs["MS2_O25"] = mass((away > home) & (total >= 3))
    probs["DC1X_O15"] = mass((home >= away) & (total >= 2))
    return probs


def _joint_half_probs(
    ht_matrix: np.ndarray,
    sh_matrix: np.ndarray,
) -> dict[str, float]:
    """1. ve 2. yari skorlarini bagimsiz varsayarak ortak yari piyasalarini hesaplar."""
    n = ht_matrix.shape[0]
    shape = (n, n, n, n)
    ht_home = np.broadcast_to(np.arange(n, dtype=int)[:, None, None, None], shape)
    ht_away = np.broadcast_to(np.arange(n, dtype=int)[None, :, None, None], shape)
    sh_home = np.broadcast_to(np.arange(n, dtype=int)[None, None, :, None], shape)
    sh_away = np.broadcast_to(np.arange(n, dtype=int)[None, None, None, :], shape)

    joint = ht_matrix[:, :, None, None] * sh_matrix[None, None, :, :]
    ht_total = ht_home + ht_away
    sh_total = sh_home + sh_away
    ft_home = ht_home + sh_home
    ft_away = ht_away + sh_away

    probs: dict[str, float] = {}
    probs["BOTH_O15"] = float(joint[(ht_total >= 2) & (sh_total >= 2)].sum())
    probs["BOTH_U15"] = float(joint[(ht_total <= 1) & (sh_total <= 1)].sum())
    probs["H_BOTH_SCORE"] = float(joint[(ht_home >= 1) & (sh_home >= 1)].sum())
    probs["A_BOTH_SCORE"] = float(joint[(ht_away >= 1) & (sh_away >= 1)].sum())

    ht_codes = _outcome_codes(ht_home, ht_away)
    ft_codes = _outcome_codes(ft_home, ft_away)
    for market, (ht_code, ft_code) in HTFT_CODES.items():
        probs[market] = float(
            joint[(ht_codes == _code_value(ht_code)) & (ft_codes == _code_value(ft_code))].sum()
        )
    return probs


def market_probs(
    matrix: np.ndarray | list[list[float]],
    *,
    ht_share: float = 0.45,
    lambda_home: float | None = None,
    lambda_away: float | None = None,
    rho: float = -0.08,
    max_goals: int | None = None,
) -> dict[str, float]:
    """Ortak skor matrisinden tum piyasa olasiliklari.

    `lambda_home`/`lambda_away` verilmezse matrisin beklenen gollerinden
    tahmin edilir. Yari modeli icin `ht_share` kullanilir.
    """
    mat = np.asarray(matrix, dtype=float)
    n = mat.shape[0]
    if max_goals is None:
        max_goals = n - 1
    probs = full_time_probs(mat)

    home_axis = np.arange(n, dtype=float)
    if lambda_home is None:
        lambda_home = float((mat.sum(axis=1) * home_axis).sum())
    if lambda_away is None:
        lambda_away = float((mat.sum(axis=0) * home_axis).sum())

    share = min(0.60, max(0.30, float(ht_share)))
    ht_matrix = score_matrix_np(
        float(lambda_home) * share,
        float(lambda_away) * share,
        rho=rho,
        max_goals=max_goals,
    )
    sh_matrix = score_matrix_np(
        float(lambda_home) * (1.0 - share),
        float(lambda_away) * (1.0 - share),
        rho=rho,
        max_goals=max_goals,
    )

    ht_home = np.arange(n, dtype=int)[:, None]
    ht_away = np.arange(n, dtype=int)[None, :]
    ht_total = ht_home + ht_away
    probs["HT_O05"] = float(ht_matrix[ht_total >= 1].sum())
    probs["HT_U05"] = float(ht_matrix[ht_total == 0].sum())
    probs["HT_O15"] = float(ht_matrix[ht_total >= 2].sum())
    probs["HT_U15"] = float(ht_matrix[ht_total <= 1].sum())

    probs["SH_O05"] = float(sh_matrix[ht_total >= 1].sum())
    probs["SH_U05"] = float(sh_matrix[ht_total == 0].sum())
    probs["SH_O15"] = float(sh_matrix[ht_total >= 2].sum())
    probs["SH_U15"] = float(sh_matrix[ht_total <= 1].sum())

    probs.update(_joint_half_probs(ht_matrix, sh_matrix))

    # Penalti verisi football-data'da yok; uydurma olasilik uretilmez.
    probs["PEN"] = 0.0
    return probs


def most_likely_score(matrix: np.ndarray | list[list[float]]) -> tuple[int, int]:
    mat = np.asarray(matrix, dtype=float)
    index = int(np.argmax(mat))
    home, away = np.unravel_index(index, mat.shape)
    return int(home), int(away)


def probabilities_for(
    lambda_home: float,
    lambda_away: float,
    *,
    rho: float = -0.08,
    max_goals: int = 10,
    ht_share: float = 0.45,
) -> tuple[list[list[float]], dict[str, float]]:
    matrix = score_matrix_np(lambda_home, lambda_away, rho=rho, max_goals=max_goals)
    return matrix.tolist(), market_probs(
        matrix,
        ht_share=ht_share,
        lambda_home=lambda_home,
        lambda_away=lambda_away,
        rho=rho,
        max_goals=max_goals,
    )
