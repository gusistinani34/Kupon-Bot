"""Walk-forward backtest, kalibrasyon ve value stratejisi simulasyonu.

Model her macta SADECE o tarihten onceki verilerle tahmin uretir. Ayni gunun
maclari once tahmin edilir, sonra model guncellenir (gelecek bilgisi sizmaz).
"""

from __future__ import annotations

import csv
import json
import logging
import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from typing import Any, Iterable, Sequence

from .config import Config
from .calibration import save_calibration
from .data.base import Fixture, FootballDataProvider, MatchRecord
from .engine.ratings import LeagueModel, Prediction
from .markets import ALL_MARKETS, MARKET_LABELS, MARKETS, market_won
from .strategy.bankroll import compute_stake
from .strategy.coupon import build_candidates, coupon_odds, select_coupon
from .utils import (
    iso_now,
    match_key,
    previous_season_code,
    recent_season_codes,
    round_money,
    season_code,
    today_local,
)


@dataclass
class Metric:
    n: int
    brier: float
    log_loss: float
    accuracy: float | None
    ece: float
    calibration: list[dict[str, Any]] = field(default_factory=list)


def _calibration_bins(
    probabilities: Sequence[float],
    outcomes: Sequence[int | bool],
    bins: int = 10,
) -> tuple[list[dict[str, Any]], float]:
    buckets: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for probability, outcome in zip(probabilities, outcomes):
        index = min(bins - 1, max(0, int(float(probability) * bins)))
        buckets[index].append((float(probability), int(bool(outcome))))

    total = len(probabilities)
    rows: list[dict[str, Any]] = []
    ece = 0.0
    for index, bucket in enumerate(buckets):
        if not bucket:
            continue
        average = sum(item[0] for item in bucket) / len(bucket)
        observed = sum(item[1] for item in bucket) / len(bucket)
        if total:
            ece += (len(bucket) / total) * abs(average - observed)
        rows.append(
            {
                "bin": f"{index / bins:.1f}-{(index + 1) / bins:.1f}",
                "n": len(bucket),
                "avg_pred": round(average, 4),
                "observed": round(observed, 4),
                "diff": round(average - observed, 4),
            }
        )
    return rows, ece


def _binary_metric(probabilities: Sequence[float], outcomes: Sequence[int | bool]) -> Metric:
    n = len(outcomes)
    if n == 0:
        return Metric(0, 0.0, 0.0, None, 0.0, [])

    clipped = [min(1.0 - 1e-12, max(1e-12, float(p))) for p in probabilities]
    brier = sum((p - int(bool(y))) ** 2 for p, y in zip(clipped, outcomes)) / n
    log_loss = -sum(
        int(bool(y)) * math.log(p) + (1 - int(bool(y))) * math.log(1.0 - p)
        for p, y in zip(clipped, outcomes)
    ) / n
    accuracy = sum(
        (p >= 0.5) == bool(y) for p, y in zip(clipped, outcomes)
    ) / n
    calibration, ece = _calibration_bins(clipped, outcomes)
    return Metric(
        n=n,
        brier=round(brier, 5),
        log_loss=round(log_loss, 5),
        accuracy=round(accuracy, 5),
        ece=round(ece, 5),
        calibration=calibration,
    )


def _multiclass_metric(
    probabilities: Sequence[tuple[float, float, float]],
    outcomes: Sequence[int],
) -> Metric:
    n = len(outcomes)
    if n == 0:
        return Metric(0, 0.0, 0.0, None, 0.0, [])

    brier = 0.0
    log_loss = 0.0
    correct = 0
    expanded_probabilities: list[float] = []
    expanded_outcomes: list[int] = []
    for probability, outcome in zip(probabilities, outcomes):
        brier += sum(
            (float(probability[index]) - (1.0 if outcome == index else 0.0)) ** 2
            for index in range(3)
        )
        actual = min(1.0 - 1e-12, max(1e-12, float(probability[outcome])))
        log_loss -= math.log(actual)
        if max(range(3), key=lambda index: probability[index]) == outcome:
            correct += 1
        for index in range(3):
            expanded_probabilities.append(float(probability[index]))
            expanded_outcomes.append(1 if outcome == index else 0)

    calibration, ece = _calibration_bins(expanded_probabilities, expanded_outcomes)
    return Metric(
        n=n,
        brier=round(brier / n, 5),
        log_loss=round(log_loss / n, 5),
        accuracy=round(correct / n, 5),
        ece=round(ece, 5),
        calibration=calibration,
    )


def _baseline_1x2(outcomes: Sequence[int]) -> Metric:
    n = len(outcomes)
    if n == 0:
        return Metric(0, 0.0, 0.0, None, 0.0, [])
    rates = [sum(1 for outcome in outcomes if outcome == index) / n for index in range(3)]
    probabilities = [tuple(rates) for _ in outcomes]
    return _multiclass_metric(probabilities, outcomes)


def _default_eval_season(today: date) -> str:
    current = season_code(today)
    if today.month == 6:
        return current
    return previous_season_code(current)


def _outcome_index(record: MatchRecord) -> int:
    if record.home_goals > record.away_goals:
        return 0
    if record.home_goals == record.away_goals:
        return 1
    return 2


def _value_simulation(
    eval_predictions: Sequence[tuple[MatchRecord, Prediction]],
    config: Config,
    *,
    guzel_maclar: bool = False,
) -> dict[str, Any]:
    by_date: dict[date, list[tuple[MatchRecord, Prediction]]] = defaultdict(list)
    for record, prediction in eval_predictions:
        by_date[record.date].append((record, prediction))

    bankroll = round_money(config.bankroll.initial)
    initial = bankroll
    coupons = 0
    wins = 0
    losses = 0
    total_staked = 0.0
    total_payout = 0.0
    odds_sum = 0.0
    series: list[dict[str, Any]] = []

    for match_date in sorted(by_date):
        items = by_date[match_date]
        pairs: list[tuple[Fixture, Prediction]] = []
        record_by_key = {}
        for record, prediction in items:
            pairs.append(
                (
                    Fixture(
                        date=record.date,
                        time=None,
                        league=record.league,
                        home=record.home,
                        away=record.away,
                        odds=record.odds,
                    ),
                    prediction,
                )
            )
            record_by_key[match_key(record.date, record.league, record.home, record.away)] = record

        sim_filters = replace(
            config.filters,
            min_final_prob=0.50 if guzel_maclar else 0.43,
            min_value=1.04 if guzel_maclar else 1.03,
            model_weight=0.70 if guzel_maclar else 0.60,
            max_leg_odds=2.20 if guzel_maclar else 2.40,
            guzel_maclar=guzel_maclar,
        )
        candidates = build_candidates(
            pairs,
            sim_filters,
            lambda _p, _m, _o: "",
            config.odds,
        )
        selected = select_coupon(
            candidates,
            sim_filters,
            allow_estimated=config.odds.allow_estimated_in_coupon,
        )
        if not selected:
            continue

        stake = compute_stake(bankroll, config.bankroll.stake_pct, config.bankroll.min_stake)
        if stake is None:
            break

        coupon_rate = coupon_odds(selected)
        won = True
        for leg in selected:
            record = record_by_key.get(leg.match_key)
            outcome = (
                market_won(
                    leg.market,
                    record.home_goals,
                    record.away_goals,
                    record.home_goals_ht,
                    record.away_goals_ht,
                )
                if record is not None
                else None
            )
            if outcome is not True:
                won = False
                break

        payout = round_money(stake * coupon_rate) if won else 0.0
        bankroll = round_money(bankroll - stake + payout)
        coupons += 1
        if won:
            wins += 1
        else:
            losses += 1
        total_staked = round_money(total_staked + stake)
        total_payout = round_money(total_payout + payout)
        odds_sum += coupon_rate
        series.append(
            {
                "date": match_date.isoformat(),
                "bankroll": bankroll,
                "stake": stake,
                "odds": round(coupon_rate, 4),
                "result": "won" if won else "lost",
            }
        )

    profit = round_money(total_payout - total_staked)
    return {
        "initial_bankroll": initial,
        "final_bankroll": bankroll,
        "coupons": coupons,
        "wins": wins,
        "losses": losses,
        "hit_pct": round(100.0 * wins / coupons, 2) if coupons else 0.0,
        "total_staked": total_staked,
        "total_payout": total_payout,
        "profit": profit,
        "roi_pct": round(100.0 * profit / total_staked, 2) if total_staked else 0.0,
        "avg_odds": round(odds_sum / coupons, 3) if coupons else 0.0,
        "series": series,
    }


def _save_report(
    config: Config,
    report: dict[str, Any],
    metrics: dict[str, Metric],
    simulation: dict[str, Any],
) -> dict[str, str]:
    reports_dir = config.app.reports_dir
    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = iso_now(config.app.timezone).replace(":", "").replace("-", "").replace("+", "_")
    base = f"backtest_{report['eval_season']}_{stamp}"
    report_path = reports_dir / f"{base}.json"
    calibration_path = reports_dir / f"{base}_calibration.csv"
    bankroll_path = reports_dir / f"{base}_bankroll.csv"

    with calibration_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["market", "bin", "n", "avg_pred", "observed", "diff"],
        )
        writer.writeheader()
        for market, metric in metrics.items():
            for row in metric.calibration:
                writer.writerow({"market": market, **row})

    with bankroll_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["date", "bankroll", "stake", "odds", "result"])
        writer.writeheader()
        for row in simulation.get("series", []):
            writer.writerow(row)

    report["files"] = {
        "report": str(report_path),
        "calibration": str(calibration_path),
        "bankroll": str(bankroll_path),
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return report["files"]


def run_backtest(
    config: Config,
    provider: FootballDataProvider,
    *,
    eval_season: str | None = None,
    history_seasons: int | None = None,
    logger: logging.Logger | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Secilen sezon icin walk-forward backtest calistirir."""
    logger = logger or logging.getLogger("kuponbot.backtest")
    today = today_local(config.app.timezone)
    eval_season = eval_season or _default_eval_season(today)
    seasons = recent_season_codes(
        today,
        history_seasons or config.data.history_seasons,
    )
    if eval_season not in seasons:
        seasons.append(eval_season)

    logger.info("Backtest sezonu: %s; indirilecek sezonlar: %s", eval_season, seasons)
    records = provider.get_results(seasons)
    if not records:
        raise RuntimeError("Backtest icin gecmis mac verisi bulunamadi.")

    grouped: dict[str, list[MatchRecord]] = defaultdict(list)
    for record in records:
        grouped[record.league].append(record)

    eval_predictions: list[tuple[MatchRecord, Prediction]] = []
    unreliable_excluded = 0
    eval_dates: list[date] = []

    for league, matches in grouped.items():
        model = LeagueModel(league, config.model)
        by_date: dict[date, list[MatchRecord]] = defaultdict(list)
        for record in matches:
            by_date[record.date].append(record)

        for match_date in sorted(by_date):
            same_day = by_date[match_date]
            for record in same_day:
                if season_code(match_date) != eval_season:
                    continue
                prediction = model.predict(record.home, record.away, match_date)
                eval_dates.append(match_date)
                if prediction.reliable:
                    eval_predictions.append((record, prediction))
                else:
                    unreliable_excluded += 1
            for record in same_day:
                model.update(
                    record.home,
                    record.away,
                    record.home_goals,
                    record.away_goals,
                    record.date,
                )

    if not eval_predictions:
        available = sorted({season_code(record.date) for record in records})
        raise RuntimeError(
            f"{eval_season} sezonu icin guvenilir tahmin uretilemedi. "
            f"Mevcut sezonlar: {available}"
        )

    outcomes_1x2: list[int] = []
    probs_1x2: list[tuple[float, float, float]] = []
    binary_probs: dict[str, list[float]] = {market: [] for market in ALL_MARKETS}
    binary_outcomes: dict[str, list[int]] = {market: [] for market in ALL_MARKETS}

    for record, prediction in eval_predictions:
        outcome = _outcome_index(record)
        outcomes_1x2.append(outcome)
        probs_1x2.append(
            (
                prediction.probs["MS1"],
                prediction.probs["DRAW"],
                prediction.probs["MS2"],
            )
        )
        for market in ALL_MARKETS:
            probability = prediction.probs.get(market)
            result = market_won(
                market,
                record.home_goals,
                record.away_goals,
                record.home_goals_ht,
                record.away_goals_ht,
            )
            if probability is None or result is None:
                continue
            binary_probs[market].append(probability)
            binary_outcomes[market].append(1 if result else 0)

    metrics: dict[str, Metric] = {"1X2": _multiclass_metric(probs_1x2, outcomes_1x2)}
    excluded_markets: list[str] = []
    calibration_warnings: list[str] = []
    for market in ALL_MARKETS:
        if not binary_probs[market]:
            excluded_markets.append(market)
            continue
        metric = _binary_metric(binary_probs[market], binary_outcomes[market])
        metrics[market] = metric
        if metric.n >= 20 and metric.ece > config.model.calibration_min_ece:
            calibration_warnings.append(
                f"{MARKET_LABELS.get(market, market)} kalibrasyonu zayif "
                f"(ECE {metric.ece:.3f}); otomatik kuponda kullanilmamali."
            )

    baseline = _baseline_1x2(outcomes_1x2)
    simulation = _value_simulation(eval_predictions, config)
    simulation_guzel = _value_simulation(eval_predictions, config, guzel_maclar=True)

    # Karşılaştırma: eski kural (dengeli) vs yeni mod (guzel_maclar)
    mode_comparison = {
        "dengeli": {
            "coupons": simulation["coupons"],
            "wins": simulation["wins"],
            "losses": simulation["losses"],
            "hit_pct": simulation["hit_pct"],
            "roi_pct": simulation["roi_pct"],
            "profit": simulation["profit"],
        },
        "guzel_maclar": {
            "coupons": simulation_guzel["coupons"],
            "wins": simulation_guzel["wins"],
            "losses": simulation_guzel["losses"],
            "hit_pct": simulation_guzel["hit_pct"],
            "roi_pct": simulation_guzel["roi_pct"],
            "profit": simulation_guzel["profit"],
        },
    }
    mode_comparison["recommendation"] = (
        "guzel_maclar"
        if simulation_guzel["roi_pct"] > simulation["roi_pct"]
        and simulation_guzel["coupons"] >= simulation["coupons"] * 0.5
        else "dengeli"
    )

    # Piyasa kalibrasyonunu diske yaz; kupon uretimi zayif piyasalari atlar.
    try:
        save_calibration(
            config.app.cache_dir,
            {
                market: {"n": metric.n, "ece": metric.ece}
                for market, metric in metrics.items()
                if market != "1X2"
            },
            logger,
        )
    except Exception as exc:  # pragma: no cover - beklenmedik disk hatasi
        logger.warning("Kalibrasyon kaydedilemedi: %s", exc)

    warnings: list[str] = list(calibration_warnings)
    main_metric = metrics["1X2"]
    if main_metric.brier >= baseline.brier:
        warnings.append(
            f"Model 1X2 Brier skoru taban oranlardan daha iyi degil "
            f"({main_metric.brier:.4f} >= {baseline.brier:.4f}); model zayif."
        )
    if main_metric.log_loss >= baseline.log_loss:
        warnings.append(
            f"Model 1X2 log loss taban oranlardan daha iyi degil "
            f"({main_metric.log_loss:.4f} >= {baseline.log_loss:.4f}); model zayif."
        )
    if main_metric.ece > 0.05:
        warnings.append(
            f"1X2 kalibrasyon zayif: ECE {main_metric.ece:.3f} (> 0.05)."
        )
    if simulation["coupons"] < 10:
        warnings.append(
            "Value simulasyonunda 10'dan az kupon olustu; orneklem kucuk, sonuclar guvenilir degil."
        )
    if simulation["roi_pct"] < 0:
        warnings.append(
            f"Backtest value ROI negatif ({simulation['roi_pct']:.2f}%). "
            "Gecmis performans gelecek garantisi degildir."
        )
    if not warnings:
        warnings.append(
            "Belirgin bir istatistiksel uyari yok; yine de gecmis performans garanti degildir."
        )

    report: dict[str, Any] = {
        "generated_at": iso_now(config.app.timezone),
        "eval_season": eval_season,
        "eval_start": min(eval_dates).isoformat() if eval_dates else None,
        "eval_end": max(eval_dates).isoformat() if eval_dates else None,
        "matches_evaluated": len(eval_predictions),
        "unreliable_excluded": unreliable_excluded,
        "source": "football-data.co.uk ucretsiz CSV (kapanis oranlari)",
        "metrics": {name: asdict(metric) for name, metric in metrics.items()},
        "excluded_markets": excluded_markets,
        "baseline_1x2": asdict(baseline),
        "value_simulation": simulation,
        "value_simulation_guzel_maclar": simulation_guzel,
        "mode_comparison": mode_comparison,
        "warnings": warnings,
    }

    if save:
        files = _save_report(config, report, metrics, simulation)
        logger.info("Backtest raporu kaydedildi: %s", files["report"])

    return report


def format_report(report: dict[str, Any]) -> str:
    """CLI icin okunabilir Turkce rapor."""
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("BACKTEST RAPORU")
    lines.append("=" * 72)
    lines.append(
        f"Sezon: {report['eval_season']}  "
        f"({report.get('eval_start')} .. {report.get('eval_end')})"
    )
    lines.append(
        f"Degerlendirilen mac: {report['matches_evaluated']}  "
        f"Guvenilmez oldugu icin dislanan: {report['unreliable_excluded']}"
    )
    lines.append("")
    lines.append("Piyasa metrikleri (Brier ve log loss dusuk olmali):")
    for name, metric in report["metrics"].items():
        label = "1X2" if name == "1X2" else MARKET_LABELS.get(name, name)
        accuracy = (
            f"{metric['accuracy'] * 100:.1f}%"
            if metric.get("accuracy") is not None
            else "-"
        )
        lines.append(
            f"  {label:<32} n={metric['n']:<5} "
            f"Brier={metric['brier']:.4f}  LogLoss={metric['log_loss']:.4f}  "
            f"Isabet={accuracy}  ECE={metric['ece']:.3f}"
        )
    baseline = report["baseline_1x2"]
    lines.append(
        f"  {'1X2 taban oran (baseline)':<32} n={baseline['n']:<5} "
        f"Brier={baseline['brier']:.4f}  LogLoss={baseline['log_loss']:.4f}"
    )
    simulation = report["value_simulation"]
    lines.append("")
    lines.append("Value stratejisi simulasyonu (kapanis oranlari, %5 kasa):")
    lines.append(
        f"  Kupon: {simulation['coupons']}  "
        f"Kazanan: {simulation['wins']}  Kaybeden: {simulation['losses']}  "
        f"Isabet: {simulation['hit_pct']:.1f}%"
    )
    lines.append(
        f"  Kasa: {simulation['initial_bankroll']:.2f} -> {simulation['final_bankroll']:.2f} TL  "
        f"Kar: {simulation['profit']:.2f} TL  ROI: {simulation['roi_pct']:.2f}%  "
        f"Ort. oran: {simulation['avg_odds']:.2f}"
    )

    sim_g = report.get("value_simulation_guzel_maclar", {})
    if sim_g:
        lines.append("")
        lines.append("Kıyas: Dengeli vs Güzel Maçlar (aynı Sezon):")
        lines.append(
            f"  Dengeli:     kupon={simulation['coupons']}  isabet={simulation['hit_pct']:.1f}%  "
            f"ROI={simulation['roi_pct']:.2f}%  kar={simulation['profit']:.2f} TL"
        )
        lines.append(
            f"  Güzel Maçlar: kupon={sim_g['coupons']}  isabet={sim_g['hit_pct']:.1f}%  "
            f"ROI={sim_g['roi_pct']:.2f}%  kar={sim_g['profit']:.2f} TL"
        )
        comp = report.get("mode_comparison", {})
        rec = comp.get("recommendation", "dengeli")
        lines.append(f"  Önerilen varsayılan: {rec.upper()}")
    lines.append("")
    lines.append("Uyarilar:")
    for warning in report["warnings"]:
        lines.append(f"  - {warning}")
    if report.get("files"):
        lines.append("")
        lines.append("Dosyalar:")
        for label, path in report["files"].items():
            lines.append(f"  {label}: {path}")
    lines.append("")
    lines.append("Not: Bu bir sanal/paper-trading arastirmasidir; yatirim tavsiyesi degildir.")
    return "\n".join(lines)
