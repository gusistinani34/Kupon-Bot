"""Aday uretimi ve kupon secimi.

Kurallar:
- Oran < min_odds (varsayilan 1.15) ise ASLA secilmez.
- p_final = model_weight * model + (1 - model_weight) * piyasa olasiligi.
- p_final * oran >= min_value ve p_final >= min_final_prob olmali.
- Ayni mactan tek secim.
- Ayni kuponda ayni ligden en fazla max_legs_per_league secim (varsayilan 1).
- Kupon 1-3 mactan olusur; uygun secim yoksa kupon uretilmez.
- Tahmini oranli secimler varsayilan olarak otomatik kupona girmez.
- Modler: garanti, dengeli, agresif, nominal, gol_kuponu.
- Cakisma onleme: Ayni takim farkli piyasalarda (orn. MS1 + O2.5) secilemez.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import Callable, Iterable, Sequence

from ..config import FilterConfig, OddsConfig
from ..data.base import Fixture
from ..engine.ratings import Prediction
from ..leagues import league_name
from ..markets import ALL_MARKETS, COMBO_MARKETS
from ..odds import estimate_odds
from ..teams import teams_match
from ..utils import normalize_team
from .filters import expected_return, passes_min_odds, passes_value

# Cakisan piyasa gruplari - ayni takim icin bu gruplardan sadece biri secilebilir
CONFLICT_GROUPS: dict[str, set[str]] = {
    "MS": {"MS1", "MSX", "MS2"},
    "DC": {"DC1X", "DC12", "DCX2"},
    "OU15": {"O15", "U15"},
    "OU25": {"O25", "U25"},
    "OU35": {"O35", "U35"},
    "KG": {"KG", "KG_YOK"},
    "COMBO_O25": {"O25_KG", "U25_KG", "DC1X_O25", "DCX2_U25"},
}

# Her piyasa icin cakisma grubunu bul
MARKET_TO_CONFLICT_GROUP: dict[str, str] = {}
for group_name, markets in CONFLICT_GROUPS.items():
    for market in markets:
        MARKET_TO_CONFLICT_GROUP[market] = group_name


@dataclass(frozen=True)
class Candidate:
    league: str
    league_name: str
    match_date: date
    kickoff: str | None
    home: str
    away: str
    market: str
    odds: float
    probability: float
    value: float
    reason: str
    odds_source: str = "gercek"
    model_probability: float | None = None
    market_probability: float | None = None
    confidence_score: float = 0.0

    @property
    def edge(self) -> float:
        return self.value - 1.0

    @property
    def edge_display(self) -> str:
        return "N/A" if self.odds_source == "tahmini" else f"{self.edge:+.1%}"

    @property
    def match_key(self) -> tuple[date, str, str, str]:
        return (self.match_date, self.league, normalize_team(self.home), normalize_team(self.away))


ReasonBuilder = Callable[[Prediction, str, float], str]


def allowed_leagues(config: FilterConfig) -> set[str]:
    """Otomatik kupona girebilecek lig kodlari.

    Tier-1 her zaman aciktir; Tier-2 yalnizca `tier2_enabled` ise eklenir.
    Iki liste de bossa kisitlama uygulanmaz (tum ligler serbest).
    """
    allowed = set(config.tier1_leagues)
    if config.tier2_enabled:
        allowed.update(config.tier2_leagues)
    return allowed


def _is_big_match(candidate: Candidate, config: FilterConfig) -> bool:
    for team in config.big_teams:
        if teams_match(candidate.home, team, threshold=88.0)[0]:
            return True
        if teams_match(candidate.away, team, threshold=88.0)[0]:
            return True
    return False


def _is_derby(home: str, away: str, config: FilterConfig) -> bool:
    """Macin derbi olup olmadigini kontrol eder."""
    home_norm = normalize_team(home).lower()
    away_norm = normalize_team(away).lower()
    match_key = f"{home_norm}-{away_norm}"
    match_key_rev = f"{away_norm}-{home_norm}"
    return match_key in config.derbies or match_key_rev in config.derbies


def _elo_percentile_rank(elo: float, league_elos: list[float]) -> float:
    """Elo'nun lig icindeki yuzde dilimini dondurur (0-1 arasi)."""
    if not league_elos:
        return 0.5
    sorted_elos = sorted(league_elos)
    idx = sum(1 for e in sorted_elos if e < elo)
    return idx / len(sorted_elos)


def _match_importance_score(
    candidate: Candidate,
    config: FilterConfig,
    league_elos: dict[str, list[float]] | None = None,
) -> float:
    """
    Mac onemi skoru hesaplar (0-1 arasi).
    - Derbi: +0.4
    - Iki populer takim: +0.3
    - Tek populer takim: +0.15
    - Elo ust kesimi (her iki takim da): +0.2
    - Elo ust kesimi (bir takim): +0.1
    """
    score = 0.0

    # Derbi kontrolu
    if _is_derby(candidate.home, candidate.away, config):
        score += 0.4

    # Populer takim kontrolu
    home_is_big = any(
        teams_match(candidate.home, t, threshold=88.0)[0]
        for t in config.big_teams
    )
    away_is_big = any(
        teams_match(candidate.away, t, threshold=88.0)[0]
        for t in config.big_teams
    )

    if home_is_big and away_is_big:
        score += 0.3
    elif home_is_big or away_is_big:
        score += 0.15

    # Elo ust kesimi kontrolu (lig elo listesi varsa)
    if league_elos and candidate.league in league_elos:
        league_elo_list = league_elos[candidate.league]
        # Takim Elo'larini tahmin edelim (model'den alinabilir ama burada basit tutalim)
        # Gercekte Prediction'da elo_diff var, ama candidate'da yok.
        # Bu fonksiyon generate.py'de elo bilgisi ile cagrilacak.
        pass

    return min(score, 1.0)


def _is_guzel_mac(
    candidate: Candidate,
    config: FilterConfig,
    league_elos: dict[str, list[float]] | None = None,
) -> bool:
    """Macin 'guzel mac' olup olmadigini kontrol eder."""
    # Sadece Tier-1 liglerde
    if candidate.league not in config.tier1_leagues:
        return False

    # Derbi mi?
    if _is_derby(candidate.home, candidate.away, config):
        return True

    # Iki populer takim mi?
    home_is_big = any(
        teams_match(candidate.home, t, threshold=88.0)[0]
        for t in config.big_teams
    )
    away_is_big = any(
        teams_match(candidate.away, t, threshold=88.0)[0]
        for t in config.big_teams
    )
    if home_is_big and away_is_big:
        return True

    # Elo ust kesimi (her iki takim da)
    if league_elos and candidate.league in league_elos:
        # Elo bilgisi icin generate.py'den gelecek
        pass

    return False


def _confidence_score(
    candidate: Candidate,
    config: FilterConfig,
) -> float:
    """
    Guzel maclar modu icin guven skoru hesaplar (value yerine).
    - p_final agirligi: confidence_weight_p_final
    - Model-piyasa uyumu agirligi: confidence_weight_model_market_agreement
    - Oran araligi agirligi: confidence_weight_odds_range
    """
    # p_final skoru (yuksek olmali)
    p_final_score = candidate.probability * config.confidence_weight_p_final

    # Model-piyasa uyumu (kucuk fark iyi)
    model_market_agreement = 0.0
    if candidate.market_probability is not None:
        diff = abs(candidate.model_probability - candidate.market_probability)
        # Fark 0 ise 1, 0.10 ise 0, uzeri negatif
        model_market_agreement = max(0.0, 1.0 - (diff / 0.10))
    model_market_score = model_market_agreement * config.confidence_weight_model_market_agreement

    # Oran araligi (1.50-2.30 arasi en iyi)
    odds_score = 0.0
    if config.guzel_maclar_odds_min <= candidate.odds <= config.guzel_maclar_odds_max:
        odds_score = 1.0
    elif candidate.odds < config.guzel_maclar_odds_min:
        odds_score = max(0.0, candidate.odds / config.guzel_maclar_odds_min)
    else:
        # Ust sinir uzerinde dusen skor
        odds_score = max(0.0, 1.0 - (candidate.odds - config.guzel_maclar_odds_max) / 2.0)
    odds_score *= config.confidence_weight_odds_range

    return p_final_score + model_market_score + odds_score


def _elimination_reason(
    candidate: Candidate,
    config: FilterConfig,
    league_elos: dict[str, list[float]] | None = None,
) -> str | None:
    """Buyuk mac elendiyse nedenini dondurur."""
    reasons = []

    if candidate.league not in config.tier1_leagues:
        reasons.append("Tier-1 lig degil")

    if getattr(config, "guzel_maclar", False):
        if not _is_guzel_mac(candidate, config, league_elos):
            if not _is_derby(candidate.home, candidate.away, config):
                reasons.append("Derbi degil")
            home_is_big = any(
                teams_match(candidate.home, t, threshold=88.0)[0]
                for t in config.big_teams
            )
            away_is_big = any(
                teams_match(candidate.away, t, threshold=88.0)[0]
                for t in config.big_teams
            )
            if not (home_is_big and away_is_big):
                reasons.append("Iki populer takim degil")

    if candidate.odds_source == "gercek" and candidate.market_probability is not None:
        diff = abs(candidate.model_probability - candidate.market_probability)
        if diff > config.max_model_market_diff:
            reasons.append(f"|model-piyasa|={diff:.2f} > {config.max_model_market_diff}")

    if candidate.odds < config.guzel_maclar_odds_min or candidate.odds > config.guzel_maclar_odds_max:
        reasons.append(f"Aralik disi oran ({candidate.odds:.2f} not in [{config.guzel_maclar_odds_min}, {config.guzel_maclar_odds_max}])")

    if reasons:
        return "; ".join(reasons)
    return None


def _score(candidate: Candidate, config: FilterConfig, current: Sequence[Candidate]) -> float:
    score = candidate.value
    if candidate.league in config.tier1_leagues:
        score += 0.03
    elif candidate.league in config.tier2_leagues:
        score += 0.01 if config.tier2_enabled else -0.02
    if _is_big_match(candidate, config):
        score += 0.02
    if candidate.odds_source == "tahmini":
        score -= 0.05
    if coupon_odds([*current, candidate]) > config.max_total_odds:
        score -= 0.10
    return score


def build_candidates(
    predictions: Iterable[tuple[Fixture, Prediction]],
    config: FilterConfig,
    reason_builder: ReasonBuilder,
    odds_config: OddsConfig | None = None,
    blocked_markets: Iterable[str] = (),
    allowed_markets: Iterable[str] | None = None,
) -> list[Candidate]:
    """Guvenilir tahminlerden filtreleri gecen adaylari uretir.

    `blocked_markets`: kalibrasyonu zayif oldugu icin otomatik kupona
    alinmayacak piyasalar.
    `allowed_markets`: sadece bu piyasalar secilebilir (None = tum piyasalar).
    Tier-2 ligler varsayilan olarak disaridadir.
    """
    candidates: list[Candidate] = []
    seen: set[tuple[date, str, str, str, str]] = set()  # (match_key, market) duplicate engelle
    blocked = set(blocked_markets)
    allowed = set(allowed_markets) if allowed_markets is not None else None
    for fixture, prediction in predictions:
        if not prediction.reliable:
            continue
        for market in ALL_MARKETS:
            if market in blocked:
                continue
            if allowed is not None and market not in allowed:
                continue
            model_prob = prediction.probs.get(market)
            if model_prob is None or model_prob <= 0.0:
                continue
            real_odds = fixture.odds.get(market)
            if real_odds is not None:
                odds = float(real_odds)
                odds_source = "gercek"
                market_prob = 1.0 / odds if odds > 0 else None
            else:
                if odds_config is None or not odds_config.estimated_enabled:
                    continue
                estimated = estimate_odds(prediction, market, odds_config)
                if estimated is None:
                    continue
                odds = estimated
                odds_source = "tahmini"
                market_prob = None

            if not passes_min_odds(odds, config.min_odds):
                continue
            if float(odds) > config.max_leg_odds:
                continue

            # FAZ C: Tum modlarda |p_model - p_piyasa| > max_model_market_diff filtresi
            if odds_source == "gercek" and market_prob is not None:
                if abs(model_prob - market_prob) > config.max_model_market_diff:
                    continue

            if getattr(config, "guzel_maclar", False):
                if fixture.league not in config.tier1_leagues:
                    continue
                # Guzel maclar modunda zaten yukarida filtrelendi ama guvenlik icin tekrar
                if (
                    odds_source == "gercek"
                    and market_prob is not None
                    and abs(model_prob - market_prob) > 0.10
                ):
                    continue

            if odds_source == "gercek" and market_prob is not None:
                p_final = (
                    config.model_weight * model_prob
                    + (1.0 - config.model_weight) * market_prob
                )
            else:
                p_final = model_prob
            if p_final < config.min_final_prob:
                continue
            if not passes_value(p_final, odds, config.min_value):
                continue

            match_key = (fixture.date, fixture.league, normalize_team(fixture.home), normalize_team(fixture.away))
            dedup_key = (match_key, market)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            candidates.append(
                Candidate(
                    league=fixture.league,
                    league_name=league_name(fixture.league),
                    match_date=fixture.date,
                    kickoff=fixture.time,
                    home=fixture.home,
                    away=fixture.away,
                    market=market,
                    odds=odds,
                    probability=float(p_final),
                    value=expected_return(p_final, odds),
                    reason=reason_builder(prediction, market, float(odds)),
                    odds_source=odds_source,
                    model_probability=float(model_prob),
                    market_probability=market_prob,
                )
            )
    candidates.sort(key=lambda item: (-item.value, -item.odds, item.league, item.home))
    return candidates


def _get_team_conflict_key(candidate: Candidate) -> tuple[str, str]:
    """Takim bazli cakisma anahtari: (takim_adi, cakisma_grubu)"""
    return (
        normalize_team(candidate.home).lower(),
        normalize_team(candidate.away).lower(),
    )


def _check_conflict(selected: list[Candidate], candidate: Candidate) -> bool:
    """Yeni aday, secilmis adaylarla cakisma kontrolu.
    
    Ayni mac icin farkli piyasa cakismasi (orn. MS1 + O25) engellenir.
    """
    # Ayni mac kontrolu (match_key ile zaten yapiliyor ama guvenlik icin)
    for sel in selected:
        if sel.match_key == candidate.match_key:
            # Ayni mac - piyasa cakismasi kontrolu
            sel_group = MARKET_TO_CONFLICT_GROUP.get(sel.market)
            cand_group = MARKET_TO_CONFLICT_GROUP.get(candidate.market)
            if sel_group and cand_group and sel_group == cand_group:
                return True  # Ayni cakisma grubunda - engelle
            # Farkli gruplar da cakisaabilir mi? (orn. MS1 + O25)
            # MS ve OU gruplari ayni takim icin cakisaabilir
            if sel_group == "MS" and cand_group in {"OU15", "OU25", "OU35", "KG", "COMBO_O25"}:
                return True
            if cand_group == "MS" and sel_group in {"OU15", "OU25", "OU35", "KG", "COMBO_O25"}:
                return True
            if sel_group == "DC" and cand_group in {"OU15", "OU25", "OU35", "KG", "COMBO_O25"}:
                return True
            if cand_group == "DC" and sel_group in {"OU15", "OU25", "OU35", "KG", "COMBO_O25"}:
                return True
    return False


def select_coupon(
    candidates: Sequence[Candidate],
    config: FilterConfig,
    *,
    mode: str = "dengeli",
    allow_estimated: bool = False,
) -> list[Candidate]:
    """En yuksek skorlu 1-3 maclik kuponu secer (yeni 4-mod sistemi).
    
    Modlar: garanti, dengeli, agresif, nominal, gol_kuponu
    - min_legs=1, max_legs=3
    - Oran araligi: 1.15 - 3.00 (config uzerinden)
    - Ayni ligden en fazla max_legs_per_league secim (varsayilan 1)
    - Ayni macin iki kez gelmemesi
    - Cakisma onleme: Ayni takim icin farkli piyasa gruplari secilemez
      (orn. MS1 + O25, DC1X + U25, KG + MS2 gibi)
    - Toplam oran siniri: hard_max_total_odds
    """
    valid_modes = {"garanti", "dengeli", "agresif", "nominal", "gol_kuponu"}
    if mode not in valid_modes:
        raise ValueError(f"Gecersiz kupon modu: {mode}. Gecerli: {valid_modes}")
    
    used_matches: set[tuple[date, str, str, str]] = set()
    league_counts: dict[str, int] = {}
    selected: list[Candidate] = []
    
    # Gol kuponu modunda sadece izin verilen piyasalar
    if mode == "gol_kuponu":
        allowed_markets = set(config.gol_kuponu_markets)
    else:
        allowed_markets = None
    
    # Filtreleme ve sirali aday listesi
    remaining = [
        item
        for item in candidates
        if (allow_estimated or item.odds_source == "gercek" or item.market in COMBO_MARKETS)
        and (allowed_markets is None or item.market in allowed_markets)
    ]
    
    # Gol kuponu modunda value skoru, diger modlarda _score fonksiyonu
    if mode == "gol_kuponu":
        remaining.sort(key=lambda item: (-item.value, -item.odds, item.league, item.home))
    else:
        # Her mod icin _score hesapla ve sirala
        # Not: _score icinde config.max_total_odds kullanilir
        ranked_candidates = []
        for item in remaining:
            score = _score(item, config, [])
            ranked_candidates.append((score, item))
        ranked_candidates.sort(key=lambda x: (-x[0], -x[1].value, -x[1].odds, x[1].league, x[1].home))
        remaining = [item for _, item in ranked_candidates]

    while remaining and len(selected) < config.max_legs:
        picked: Candidate | None = None
        for candidate in remaining:
            # Ayni mac kontrolu (match_key + market unique olmali)
            if candidate.match_key in used_matches:
                continue
            # Lig siniri kontrolu
            if league_counts.get(candidate.league, 0) >= config.max_legs_per_league:
                continue
            # Toplam oran siniri kontrolu (hard limit)
            if coupon_odds([*selected, candidate]) > config.hard_max_total_odds:
                continue
            # Cakisma kontrolu (aynı takım farklı piyasa)
            if _check_conflict(selected, candidate):
                continue
            
            picked = candidate
            break
        
        if picked is None:
            break
        
        selected.append(picked)
        remaining.remove(picked)
        used_matches.add(picked.match_key)
        league_counts[picked.league] = league_counts.get(picked.league, 0) + 1
        
        # GUARD: Ayni mac_key'den baska candidate varsa onlari da remaining'den sil
        remaining = [c for c in remaining if c.match_key != picked.match_key]

    # Minimum bacak sayisi kontrolu
    if len(selected) < config.min_legs:
        return []
    
    # Tarih/saat/sigraya gore sirala
    selected.sort(key=lambda item: (item.match_date, item.kickoff or "99:99", item.league))
    return selected


def coupon_odds(legs: Sequence[Candidate]) -> float:
    """Kupon orani = secim oranlarinin carpimi."""
    product = 1.0
    for leg in legs:
        product *= leg.odds
    return round(product, 4)
