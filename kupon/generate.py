"""Gunluk ve canli kupon uretim servisi.

- Gunluk kupon: bugunun henuz baslamamis maclarindan, gunde tek kupon.
- Canli kupon: kickoff'u son `live.window_minutes` dakika icinde baslamis
  ve henuz sonucu gelmemis maclardan; her tiklamada yeni kupon uretilebilir.
- Her iki modda da kupon 2-3 mactan olusur ve ayni mac birden fazla kuponda
  kullanilmaz.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from .calibration import blocked_markets
from .config import Config
from .data.base import Fixture, FootballDataProvider, NullInjuryProvider
from .data.cache import Cancelled, DataError
from .db import add_predictions, get_current_bankroll, insert_coupon, log_event
from .engine.predictor import Predictor
from .engine.ratings import update_models
from .leagues import league_name
from .markets import MARKETS
from .model_store import _config_hash, load_state, save_state, state_path
from .strategy.bankroll import decide_stake
from .strategy.coupon import Candidate, build_candidates, coupon_odds, select_coupon, _is_guzel_mac, _is_derby, _elimination_reason
from .odds import estimate_odds
from .teams import teams_match
from .utils import (
    iso_now,
    kickoff_datetime,
    match_key,
    now_local,
    recent_season_codes,
    today_local,
)


@dataclass
class GenerateResult:
    coupon_date: date
    coupon_id: int | None = None
    message: str = ""
    fixtures_count: int = 0
    reliable_count: int = 0
    candidate_count: int = 0
    selected: list[Candidate] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    stake: float | None = None
    bankroll_before: float | None = None
    warning: str | None = None
    saved: bool = False
    source: str = "daily"
    live_count: int = 0
    mode: str = "dengeli"
    explanation: str = ""


MODE_FILTERS: dict[str, dict[str, float | int]] = {
    "garanti": {
        "min_final_prob": 0.55,
        "min_value": 1.08,
        "max_leg_odds": 2.00,
        "model_weight": 0.70,
        "max_legs": 2,
    },
    "dengeli": {
        "min_final_prob": 0.45,
        "min_value": 1.04,
        "max_leg_odds": 2.40,
        "model_weight": 0.55,
        "max_legs": 3,
    },
    "agresif": {
        "min_final_prob": 0.40,
        "min_value": 1.02,
        "max_leg_odds": 2.80,
        "model_weight": 0.45,
        "max_legs": 3,
    },
    "nominal": {
        "min_final_prob": 0.38,
        "min_value": 1.01,
        "max_leg_odds": 3.00,
        "model_weight": 0.40,
        "max_legs": 3,
    },
    "gol_kuponu": {
        "min_final_prob": 0.45,
        "min_value": 1.03,
        "max_leg_odds": 2.50,
        "model_weight": 0.55,
        "max_legs": 3,
        "gol_kuponu": True,
    },
}


def _mode_filters(config: Config, mode: str):
    if mode not in MODE_FILTERS:
        raise ValueError("Gecersiz kupon modu")
    
    # Baslangic: base config degerleri
    base = {
        "min_final_prob": config.filters.min_final_prob,
        "min_value": config.filters.min_value,
        "model_weight": config.filters.model_weight,
        "max_leg_odds": config.filters.max_leg_odds,
        "max_total_odds": config.filters.max_total_odds,
        "hard_max_total_odds": config.filters.hard_max_total_odds,
        "min_legs": config.filters.min_legs,
        "max_legs": config.filters.max_legs,
        "tier2_enabled": config.filters.tier2_enabled,
    }
    
    # MODE_FILTERS defaultlari uygula (base uzerine yazar)
    mode_defaults = MODE_FILTERS[mode]
    gol_kuponu_flag = mode_defaults.pop("gol_kuponu", False)
    # guzel_maclar flag'i eski mod icin
    guzel_maclar_flag = mode_defaults.pop("guzel_maclar", False)
    base.update(mode_defaults)
    
    # Mod-ozel config override'larini uygula (garanti/dengeli/agresif/nominal)
    mode_cfg = getattr(config.filters, mode, None)
    if mode_cfg is not None:
        for field_name in ("min_final_prob", "min_value", "model_weight", "max_leg_odds",
                           "max_total_odds", "hard_max_total_odds", "min_legs", "max_legs", "tier2_enabled"):
            val = getattr(mode_cfg, field_name, None)
            if val is not None:
                base[field_name] = val
    
    # Config'den override varsa uygula (gol_kuponu icin)
    if mode == "gol_kuponu":
        base.update({
            "min_final_prob": config.filters.gol_kuponu_min_final_prob,
            "min_value": config.filters.gol_kuponu_min_value,
            "max_leg_odds": config.filters.gol_kuponu_max_leg_odds,
            "model_weight": config.filters.gol_kuponu_model_weight,
            "max_legs": config.filters.gol_kuponu_max_legs,
        })
    
    return replace(config.filters, **base)


def _event(
    conn: sqlite3.Connection,
    logger: logging.Logger,
    config: Config,
    level: str,
    action: str,
    message: str,
) -> None:
    log_event(conn, iso_now(config.app.timezone), level, action, message)
    logger.log(getattr(logging, level.upper(), logging.INFO), message)


def _fetch_fixtures(
    provider: FootballDataProvider,
    force_refresh: bool,
) -> list[Fixture]:
    """Saglayici destekliyorsa cache'i atlayarak taze fikstur ister."""
    if force_refresh:
        try:
            return provider.get_fixtures(force_refresh=True)
        except TypeError:
            pass
    return provider.get_fixtures()


def _raise_if_cancelled(provider: FootballDataProvider) -> None:
    event = getattr(provider, "cancel_event", None)
    if event is not None and event.is_set():
        raise Cancelled()


def _used_match_keys(
    conn: sqlite3.Connection,
    target_dates: list[date],
) -> set[tuple[date, str, str, str]]:
    """Ayni gun/gece olusturulmus kuponlardaki maclari tekrar kullanma."""
    if not target_dates:
        return set()
    placeholders = ",".join("?" for _ in target_dates)
    rows = conn.execute(
        f"""
        SELECT s.match_date, s.league, s.home_team, s.away_team
        FROM selections s
        JOIN coupons c ON c.id = s.coupon_id
        WHERE c.coupon_date IN ({placeholders})
        """,
        tuple(item.isoformat() for item in target_dates),
    ).fetchall()
    keys: set[tuple[date, str, str, str]] = set()
    for row in rows:
        try:
            match_date = date.fromisoformat(str(row["match_date"]))
        except ValueError:
            continue
        keys.add(
            match_key(
                match_date,
                str(row["league"]),
                str(row["home_team"]),
                str(row["away_team"]),
            )
        )
    return keys


def _generate_coupon(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger,
    *,
    mode: str,
    coupon_mode: str = "dengeli",
    target_date: date | None = None,
    dry_run: bool = False,
    force_refresh: bool = False,
    live_window_minutes: int | None = None,
    now: datetime | None = None,
    explain: bool = False,
) -> GenerateResult:
    if mode not in {"daily", "live"}:
        raise ValueError("Gecersiz kupon modu")
    coupon_mode = coupon_mode.lower()
    filter_config = _mode_filters(config, coupon_mode)

    target_date = target_date or today_local(config.app.timezone)
    date_text = target_date.isoformat()
    now_dt = now or now_local(config.app.timezone)
    is_live = mode == "live"
    source = "live" if is_live else "daily"

    if not is_live:
        # FAZ B: Ayni gun icin ayni modda zaten kupon var mi kontrol et
        # (farkli modlarda kupon olusturulabilir)
        existing = conn.execute(
            "SELECT id FROM coupons "
            "WHERE coupon_date = ? AND type = 'bot' AND source = 'daily' AND mode = ?",
            (date_text, coupon_mode),
        ).fetchone()
        if existing is not None:
            message = f"{target_date} icin {coupon_mode} kuponu zaten var (#{existing['id']})."
            logger.info(message)
            return GenerateResult(
                coupon_date=target_date,
                coupon_id=int(existing["id"]),
                message=message,
                source=source,
                mode=coupon_mode,
            )

    injury_provider = NullInjuryProvider()
    if not injury_provider.available:
        logger.info(injury_provider.describe())

    try:
        all_fixtures = _fetch_fixtures(provider, force_refresh)
    except DataError as exc:
        message = f"Mac listesi alinamadi: {exc}"
        _event(conn, logger, config, "ERROR", "generate", message)
        return GenerateResult(coupon_date=target_date, message=message, source=source)
    _raise_if_cancelled(provider)

    leagues = set(config.data.leagues)
    fixtures: list[Fixture] = []
    skipped = 0
    missing_time = 0

    if is_live:
        window = timedelta(
            minutes=int(live_window_minutes or config.live.window_minutes)
        )
        days = {target_date, target_date - timedelta(days=1)}
        for fixture in all_fixtures:
            if fixture.league not in leagues or fixture.date not in days:
                continue
            kickoff = kickoff_datetime(
                fixture.date, fixture.time, config.app.timezone
            )
            if kickoff is None:
                missing_time += 1
                continue
            if kickoff <= now_dt and (now_dt - kickoff) <= window:
                fixtures.append(fixture)
    else:
        # FAZ B: generate_days gunluk pencere (bugun + ileri gunler)
        cutoff = now_dt + timedelta(minutes=5)
        generate_days = filter_config.generate_days
        target_dates = {target_date + timedelta(days=i) for i in range(generate_days)}
        for fixture in all_fixtures:
            if fixture.league not in leagues or fixture.date not in target_dates:
                continue
            kickoff = kickoff_datetime(
                fixture.date, fixture.time, config.app.timezone
            )
            if kickoff is not None and kickoff <= cutoff:
                skipped += 1
                continue
            fixtures.append(fixture)

    if not fixtures:
        if is_live:
            message = (
                f"Şu anda canlı maç yok: son {int((live_window_minutes or config.live.window_minutes))} "
                "dakikada başlamış uygun maç bulunamadı."
            )
            if missing_time:
                message += f" {missing_time} maçta saat bilgisi yok."
        else:
            message = f"{target_date}: bugun mac yok."
            if skipped:
                message += f" ({skipped} baslamis mac atlandi.)"
        _event(conn, logger, config, "WARNING", "generate", message)
        return GenerateResult(
            coupon_date=target_date,
            message=message,
            source=source,
            live_count=0,
            mode=coupon_mode,
        )

    seasons = recent_season_codes(target_date, config.data.history_seasons)
    try:
        records = provider.get_results(seasons)
    except DataError as exc:
        message = f"Gecmis sonuc verisi alinamadi: {exc}"
        _event(conn, logger, config, "ERROR", "generate", message)
        return GenerateResult(
            coupon_date=target_date,
            message=message,
            source=source,
            live_count=len(fixtures) if is_live else 0,
            mode=coupon_mode,
        )

    if not records:
        message = "Gecmis sonuc verisi yok; model kurulamadigi icin kupon uretilmedi."
        _event(conn, logger, config, "ERROR", "generate", message)
        return GenerateResult(
            coupon_date=target_date,
            message=message,
            source=source,
            live_count=len(fixtures) if is_live else 0,
            mode=coupon_mode,
        )
    _raise_if_cancelled(provider)

    completed = {
        match_key(record.date, record.league, record.home, record.away)
        for record in records
    }
    fixtures = [
        fixture
        for fixture in fixtures
        if match_key(fixture.date, fixture.league, fixture.home, fixture.away)
        not in completed
    ]

    used_dates = (
        [target_date, target_date - timedelta(days=1)]
        if is_live
        else list(target_dates)
    )
    
    # FAZ B: allow_match_reuse_across_coupons kontrolu
    # Eger true ise, ayni gun farkli modlardaki kuponlardaki maclari tekrar kullanmaya izin ver
    if filter_config.allow_match_reuse_across_coupons and not is_live:
        # Sadece ayni moddaki kuponlardaki maclari engelle
        used = set()
        for d in used_dates:
            rows = conn.execute(
                """
                SELECT s.match_date, s.league, s.home_team, s.away_team
                FROM selections s
                JOIN coupons c ON c.id = s.coupon_id
                WHERE c.coupon_date = ? AND c.type = 'bot' AND c.source = 'daily' AND c.mode = ?
                """,
                (d.isoformat(), coupon_mode),
            ).fetchall()
            for row in rows:
                try:
                    match_date = date.fromisoformat(str(row["match_date"]))
                except ValueError:
                    continue
                used.add(
                    match_key(
                        match_date,
                        str(row["league"]),
                        str(row["home_team"]),
                        str(row["away_team"]),
                    )
                )
    else:
        used = _used_match_keys(conn, used_dates)
    
    before_used = len(fixtures)
    fixtures = [
        fixture
        for fixture in fixtures
        if match_key(fixture.date, fixture.league, fixture.home, fixture.away)
        not in used
    ]
    used_skipped = before_used - len(fixtures)
    live_count = len(fixtures) if is_live else 0

    if not fixtures:
        if used_skipped:
            message = (
                "Canlı maçların tamamı mevcut kuponlarda kullanılmış; "
                "yeni maç bulunamadı."
            )
        elif is_live:
            message = "Canlı maçlar tamamlanmış görünüyor; kupon üretilmedi."
        else:
            message = f"{target_date}: maclar tamamlanmis gorunuyor; kupon uretilmedi."
        _event(conn, logger, config, "WARNING", "generate", message)
        return GenerateResult(
            coupon_date=target_date,
            message=message,
            source=source,
            live_count=live_count,
            mode=coupon_mode,
        )

    state = load_state(
        state_path(config.app.cache_dir),
        logger,
        config_hash=_config_hash(config.model),
    )
    if state is None:
        models = {}
        seen: set[tuple[str, date, str, str]] = set()
    else:
        models = state.models
        seen = state.seen
        if not models and seen:
            seen = set()
    seen = update_models(models, records, config.model, seen)
    save_state(
        state_path(config.app.cache_dir),
        models,
        seen,
        logger,
        config_hash=_config_hash(config.model),
    )
    _raise_if_cancelled(provider)
    predictor = Predictor(models)
    predictions = []
    for fixture in fixtures:
        prediction = predictor.predict(fixture)
        if prediction is not None:
            predictions.append((fixture, prediction))

    reliable_count = sum(1 for _, prediction in predictions if prediction.reliable)
    blocked = blocked_markets(
        config.app.cache_dir,
        config.model.calibration_min_ece,
        logger=logger,
    )
    
    # FAZ B: Gol kuponu modu icin piyasa filtresi
    allowed_markets = None
    if coupon_mode == "gol_kuponu":
        allowed_markets = filter_config.gol_kuponu_markets
    
    candidates = build_candidates(
        predictions,
        filter_config,
        Predictor.reason,
        config.odds,
        blocked_markets=blocked,
        allowed_markets=allowed_markets,
    )
    selected = select_coupon(
        candidates,
        filter_config,
        mode=coupon_mode,
        allow_estimated=config.odds.allow_estimated_in_coupon,
    )

    explanation_lines: list[str] = []
    if explain:
        explanation_lines.append(f"Mod: {coupon_mode}")
        explanation_lines.append(f"Toplam aday: {len(candidates)}")
        explanation_lines.append(f"Seçilen: {len(selected)}")
        selected_keys = {(c.match_key, c.market) for c in selected}
        for c in candidates:
            mark = "✓ SEÇİLDİ" if (c.match_key, c.market) in selected_keys else "✗ REDDEDİLDİ"
            reason_parts = [f"{c.market} oran={c.odds:.2f} p_final={c.probability:.3f} value={c.value:.3f} kaynak={c.odds_source}"]
            if c.odds_source == "tahmini":
                reason_parts.append("tahmini oran")
            if coupon_mode == "guzel_maclar":
                reason_parts.append("guzel_maclar modu (yalnizca Tier1)")
            explanation_lines.append(f"  {mark} | {c.league_name} | {c.home} - {c.away} | {' | '.join(reason_parts)}")
            explanation_lines.append(f"      Gerekçe: {c.reason}")

    selected_keys = {(candidate.match_key, candidate.market) for candidate in selected}
    created_at = iso_now(config.app.timezone)
    prediction_rows = []
    for fixture, prediction in predictions:
        key = match_key(fixture.date, fixture.league, fixture.home, fixture.away)
        for market in MARKETS:
            odds = fixture.odds.get(market)
            probability = prediction.probs[market]
            prediction_rows.append(
                {
                    "match_date": fixture.date.isoformat(),
                    "kickoff_time": fixture.time,
                    "league": fixture.league,
                    "league_name": league_name(fixture.league),
                    "home_team": fixture.home,
                    "away_team": fixture.away,
                    "market": market,
                    "model_prob": probability,
                    "odds": odds,
                    "value": probability * odds if odds is not None else None,
                    "selected": (key, market) in selected_keys,
                    "reliable": prediction.reliable,
                    "reliability_note": prediction.reliability_note,
                }
            )

    if not selected:
        prefix = "Canlı maçlarda value yok" if is_live else "Bugün value yok"
        if candidates:
            message = (
                f"{prefix}: {len(fixtures)} mac, {reliable_count} guvenilir tahmin, "
                f"{len(candidates)} aday; kupon kurallari (lig cesitliligi / 2-3 mac) saglanmadi."
            )
        else:
            message = (
                f"{prefix}: {len(fixtures)} mac, {reliable_count} guvenilir tahmin, 0 aday."
            )
        if skipped:
            message += f" {skipped} baslamis mac atlandi."
        if not dry_run and not is_live:
            add_predictions(conn, date_text, created_at, prediction_rows)
        _event(conn, logger, config, "INFO", "generate", message)
        return GenerateResult(
            coupon_date=target_date,
            message=message,
            fixtures_count=len(fixtures),
            reliable_count=reliable_count,
            candidate_count=len(candidates),
            candidates=candidates,
            explanation="\n".join(explanation_lines) if explain else "",
            saved=not dry_run and not is_live,
            source=source,
            live_count=live_count,
            mode=coupon_mode,
        )

    bankroll = get_current_bankroll(conn)
    
    # FAZ B: Gunluk toplam risk siniri kontrolu (sadece gunluk mod icin)
    if not is_live and filter_config.daily_max_risk_pct > 0:
        max_daily_risk = bankroll * filter_config.daily_max_risk_pct
        # Bugunku tum bot kuponlarinin bahis toplami
        today_staked = conn.execute(
            """
            SELECT COALESCE(SUM(stake), 0) FROM coupons
            WHERE coupon_date = ? AND type = 'bot' AND source = 'daily'
            """,
            (date_text,),
        ).fetchone()[0]
        proposed_stake = decide_stake(bankroll, config.bankroll).stake or 0
        if today_staked + proposed_stake > max_daily_risk + 0.005:
            message = (
                f"Gunluk risk siniri asi: bugun yatirilan {today_staked:.2f} TL + "
                f"yeni bahis {proposed_stake:.2f} TL > limit {max_daily_risk:.2f} TL "
                f"(%{filter_config.daily_max_risk_pct*100:.0f} kasa). Kupon uretilemedi."
            )
            _event(conn, logger, config, "WARNING", "generate", message)
            return GenerateResult(
                coupon_date=target_date,
                message=message,
                fixtures_count=len(fixtures),
                reliable_count=reliable_count,
                candidate_count=len(candidates),
                source=source,
                live_count=live_count,
                mode=coupon_mode,
            )

    decision = decide_stake(bankroll, config.bankroll)
    if decision.stake is None:
        if not dry_run and not is_live:
            add_predictions(conn, date_text, created_at, prediction_rows)
        _event(conn, logger, config, "WARNING", "generate", decision.message)
        return GenerateResult(
            coupon_date=target_date,
            message=decision.message,
            fixtures_count=len(fixtures),
            reliable_count=reliable_count,
            candidate_count=len(candidates),
            selected=selected,
            candidates=candidates,
            bankroll_before=bankroll,
            warning=decision.warning,
            explanation="\n".join(explanation_lines) if explain else "",
            saved=not dry_run and not is_live,
            source=source,
            live_count=live_count,
            mode=coupon_mode,
        )

    odds_product = coupon_odds(selected)
    if dry_run:
        label = "Canlı kupon" if is_live else "Kupon"
        return GenerateResult(
            coupon_date=target_date,
            message=(
                f"Dry-run {label.lower()}: {len(selected)} secim, kupon orani "
                f"{odds_product:.2f}, bahis {decision.stake:.2f} TL, "
                f"kasa {bankroll:.2f} TL."
            ),
            fixtures_count=len(fixtures),
            reliable_count=reliable_count,
            candidate_count=len(candidates),
            selected=selected,
            candidates=candidates,
            stake=decision.stake,
            bankroll_before=bankroll,
            warning=decision.warning,
            explanation="\n".join(explanation_lines) if explain else "",
            source=source,
            live_count=live_count,
            mode=coupon_mode,
        )

    if not is_live:
        add_predictions(conn, date_text, created_at, prediction_rows)

    selections_payload = [
        {
            "match_date": candidate.match_date.isoformat(),
            "kickoff_time": candidate.kickoff,
            "league": candidate.league,
            "league_name": candidate.league_name,
            "home_team": candidate.home,
            "away_team": candidate.away,
            "market": candidate.market,
            "odds": candidate.odds,
            "odds_source": candidate.odds_source,
            "model_prob": candidate.model_probability or candidate.probability,
            "edge": candidate.edge,
            "reason": candidate.reason,
        }
        for candidate in selected
    ]

    try:
        coupon_id, bankroll_before = insert_coupon(
            conn,
            created_at=created_at,
            coupon_date=date_text,
            type_="bot",
            source=source,
            stake=decision.stake,
            odds_snapshot=odds_product,
            selections=selections_payload,
            mode=coupon_mode,
            note=(
                f"Canli kupon ({len(selected)} mac)"
                if is_live
                else f"Otomatik kupon ({len(selected)} mac)"
            ),
        )
    except sqlite3.IntegrityError:
        message = f"{target_date} icin kupon zaten olusturulmus."
        _event(conn, logger, config, "WARNING", "generate", message)
        return GenerateResult(
            coupon_date=target_date,
            message=message,
            selected=selected,
            source=source,
            live_count=live_count,
            mode=coupon_mode,
        )

    label = "Canlı kupon" if is_live else "Kupon"
    message = (
        f"{label} #{coupon_id}: {len(selected)} mac, oran {odds_product:.2f}, "
        f"bahis {decision.stake:.2f} TL, kasa {bankroll_before:.2f} TL."
    )
    _event(conn, logger, config, "INFO", "generate", message)
    if decision.warning:
        _event(conn, logger, config, "WARNING", "bankroll", decision.warning)

    return GenerateResult(
        coupon_date=target_date,
        coupon_id=coupon_id,
        message=message,
        fixtures_count=len(fixtures),
        reliable_count=reliable_count,
        candidate_count=len(candidates),
        selected=selected,
        candidates=candidates,
        stake=decision.stake,
        bankroll_before=bankroll_before,
        warning=decision.warning,
        explanation="\n".join(explanation_lines) if explain else "",
        saved=True,
        source=source,
        live_count=live_count,
        mode=coupon_mode,
    )


def generate_daily_coupon(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger | None = None,
    *,
    target_date: date | None = None,
    dry_run: bool = False,
    force_refresh: bool = False,
    now: datetime | None = None,
    coupon_mode: str = "dengeli",
    explain: bool = False,
) -> GenerateResult:
    """Belirtilen gun icin tek bir gunluk sanal kupon uretir."""
    return _generate_coupon(
        conn,
        config,
        provider,
        logger or logging.getLogger("kuponbot.generate"),
        mode="daily",
        coupon_mode=coupon_mode,
        target_date=target_date,
        dry_run=dry_run,
        force_refresh=force_refresh,
        now=now,
        explain=explain,
    )


def generate_live_coupon(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger | None = None,
    *,
    target_date: date | None = None,
    dry_run: bool = False,
    force_refresh: bool = False,
    live_window_minutes: int | None = None,
    now: datetime | None = None,
    coupon_mode: str = "dengeli",
) -> GenerateResult:
    """Su an canli olan maclardan yeni bir sanal kupon uretir."""
    return _generate_coupon(
        conn,
        config,
        provider,
        logger or logging.getLogger("kuponbot.generate"),
        mode="live",
        coupon_mode=coupon_mode,
        target_date=target_date,
        dry_run=dry_run,
        force_refresh=force_refresh,
        live_window_minutes=live_window_minutes,
        now=now,
    )


def generate_all_daily_coupons(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger | None = None,
    *,
    target_date: date | None = None,
    dry_run: bool = False,
    force_refresh: bool = False,
    now: datetime | None = None,
    modes: list[str] | None = None,
) -> list[GenerateResult]:
    """Gunluk tum modlarda kupon uretir (GunUN KUPONLARI butonu icin).

    Varsayilan modlar: guvenli, dengeli, gol_kuponu, value, guzel_maclar
    Her mod icin ayrı kupon uretilir; basarisiz/boş olanlar atlanir.
    """
    if modes is None:
        modes = ["guvenli", "dengeli", "gol_kuponu", "value", "guzel_maclar"]
    
    logger = logger or logging.getLogger("kuponbot.generate")
    results: list[GenerateResult] = []
    
    for mode in modes:
        try:
            result = generate_daily_coupon(
                conn,
                config,
                provider,
                logger,
                target_date=target_date,
                dry_run=dry_run,
                force_refresh=force_refresh,
                now=now,
                coupon_mode=mode,
            )
            results.append(result)
            if result.coupon_id:
                logger.info(f"Mod {mode}: {result.message}")
            else:
                logger.info(f"Mod {mode}: {result.message}")
        except Exception as e:
            logger.exception(f"Mod {mode} icin kupon uretilemedi: {e}")
            results.append(GenerateResult(
                coupon_date=target_date or today_local(config.app.timezone),
                message=f"Mod {mode}: Hata - {e}",
                source="daily",
            ))
    
    return results


def generate_daily_picks(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger | None = None,
    *,
    target_date: date | None = None,
    dry_run: bool = False,
    force_refresh: bool = False,
    now: datetime | None = None,
) -> list[GenerateResult]:
    """Gunluk tekli pick'leri uretir (type='pick', sabit 1 birim).

    En guvenilir tekil secimleri (piyasa cesitli) bulur ve kaydeder.
    Ana kasadan bagimsiz, sabit birim uzerinden ayrı sanal takip.
    """
    if not config.filters.pick_enabled:
        return []
    
    logger = logger or logging.getLogger("kuponbot.generate")
    target_date = target_date or today_local(config.app.timezone)
    date_text = target_date.isoformat()
    now_dt = now or now_local(config.app.timezone)
    filter_config = config.filters
    
    # Fiksturlari topla (generate_days gunluk pencere)
    try:
        all_fixtures = provider.get_fixtures()
    except DataError as exc:
        logger.error(f"Mac listesi alinamadi: {exc}")
        return []
    
    leagues = set(config.data.leagues)
    generate_days = filter_config.generate_days
    target_dates = {target_date + timedelta(days=i) for i in range(generate_days)}
    
    fixtures: list[Fixture] = []
    cutoff = now_dt + timedelta(minutes=5)
    for fixture in all_fixtures:
        if fixture.league not in leagues or fixture.date not in target_dates:
            continue
        kickoff = kickoff_datetime(fixture.date, fixture.time, config.app.timezone)
        if kickoff is not None and kickoff <= cutoff:
            continue
        fixtures.append(fixture)
    
    if not fixtures:
        return []
    
    # Geçmis veriler ve model
    seasons = recent_season_codes(target_date, config.data.history_seasons)
    try:
        records = provider.get_results(seasons)
    except DataError:
        return []
    
    completed = {
        match_key(record.date, record.league, record.home, record.away)
        for record in records
    }
    fixtures = [
        f for f in fixtures
        if match_key(f.date, f.league, f.home, f.away) not in completed
    ]
    
    if not fixtures:
        return []
    
    state = load_state(
        state_path(config.app.cache_dir),
        logger,
        config_hash=_config_hash(config.model),
    )
    if state is None:
        models = {}
        seen: set[tuple[str, date, str, str]] = set()
    else:
        models = state.models
        seen = state.seen
        if not models and seen:
            seen = set()
    seen = update_models(models, records, config.model, seen)
    save_state(
        state_path(config.app.cache_dir),
        models,
        seen,
        logger,
        config_hash=_config_hash(config.model),
    )
    predictor = Predictor(models)
    
    predictions = []
    for fixture in fixtures:
        prediction = predictor.predict(fixture)
        if prediction is not None and prediction.reliable:
            predictions.append((fixture, prediction))
    
    if not predictions:
        return []
    
    blocked = blocked_markets(
        config.app.cache_dir,
        config.model.calibration_min_ece,
        logger=logger,
    )
    
    # Pick icin ozel filtreler (daha yuksek min_final_prob, min_value)
    from dataclasses import replace
    pick_filter_config = replace(filter_config,
        min_final_prob=filter_config.pick_min_final_prob,
        min_value=filter_config.pick_min_value,
        max_legs=1,  # Tekli pick
        min_legs=1,
    )
    
    candidates = build_candidates(
        predictions,
        pick_filter_config,
        Predictor.reason,
        config.odds,
        blocked_markets=blocked,
    )
    
    if not candidates:
        return []
    
    # En iyi N pick'i sec (piyasa cesitliligi icin: ayni piyasadan max 1)
    selected_picks: list[Candidate] = []
    used_markets: set[str] = set()
    used_matches: set[tuple] = set()
    
    for candidate in candidates:
        if len(selected_picks) >= filter_config.pick_max_per_day:
            break
        if candidate.match_key in used_matches:
            continue
        if candidate.market in used_markets:
            continue
        selected_picks.append(candidate)
        used_matches.add(candidate.match_key)
        used_markets.add(candidate.market)
    
    if not selected_picks:
        return []
    
    # Pick'leri kaydet (type='pick', sabit stake)
    created_at = iso_now(config.app.timezone)
    stake = filter_config.pick_stake_unit
    results: list[GenerateResult] = []
    
    for pick in selected_picks:
        if dry_run:
            results.append(GenerateResult(
                coupon_date=target_date,
                message=f"Dry-run Pick: {pick.market} {pick.odds:.2f} @ {pick.league_name} {pick.home}-{pick.away}",
                selected=[pick],
                stake=stake,
                source="pick",
            ))
            continue
        
        try:
            coupon_id, bankroll_before = insert_coupon(
                conn,
                created_at=created_at,
                coupon_date=date_text,
                type_="bot",
                source="pick",
                stake=stake,
                odds_snapshot=pick.odds,
                selections=[{
                    "match_date": pick.match_date.isoformat(),
                    "kickoff_time": pick.kickoff,
                    "league": pick.league,
                    "league_name": pick.league_name,
                    "home_team": pick.home,
                    "away_team": pick.away,
                    "market": pick.market,
                    "odds": pick.odds,
                    "odds_source": pick.odds_source,
                    "model_prob": pick.model_probability or pick.probability,
                    "edge": pick.edge,
                    "reason": pick.reason,
                }],
                mode="pick",
                note=f"Tekli Pick #{len(results)+1}",
            )
            results.append(GenerateResult(
                coupon_date=target_date,
                coupon_id=coupon_id,
                message=f"Pick #{coupon_id}: {pick.market} {pick.odds:.2f} @ {pick.league_name} {pick.home}-{pick.away}",
                selected=[pick],
                stake=stake,
                bankroll_before=bankroll_before,
                saved=True,
                source="pick",
            ))
        except sqlite3.IntegrityError:
            continue
    
    return results


def explain_no_coupon(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger,
    *,
    target_date: date | None = None,
    days: int = 1,
    mode: str = "dengeli",
) -> str:
    """Neden kupon cikmadi? Huni (funnel) analizi yapar.

    Adimlar:
    1. Fikstur sayisi (tarih penceresi icindeki)
    2. Guvenilir tahmin sayisi
    3. Toplam aday (mac x piyasa)
    4. min_odds filtresinden kalan
    5. max_leg_odds filtresinden kalan
    6. min_final_prob filtresinden kalan
    7. min_value filtresinden kalan
    8. Kalibrasyon kapisindan (blocked markets) kalan
    9. select_coupon kisitlamalari (lig, toplam oran, min_legs)
    10. Piyasa bazinda kiriilim
    11. Buyuk mac bazinda kiriilim
    """
    from collections import Counter
    from kupon.strategy.coupon import _is_guzel_mac, _is_derby, _elimination_reason
    from kupon.teams import teams_match

    target_date = target_date or today_local(config.app.timezone)
    filter_config = _mode_filters(config, mode)

    # --- 1. Fiksturlari topla (gun + istege bagli olarak onceki gunler) ---
    all_fixtures = provider.get_fixtures()
    leagues = set(config.data.leagues)
    date_range = [target_date - timedelta(days=i) for i in range(days)]

    raw_fixtures: list[Fixture] = []
    for fixture in all_fixtures:
        if fixture.league not in leagues:
            continue
        if fixture.date not in date_range:
            continue
        raw_fixtures.append(fixture)

    if not raw_fixtures:
        return f"{target_date} icin fikstur yok (ligler: {', '.join(sorted(leagues))})."

    # Tamamlanmis maclari el
    seasons = recent_season_codes(target_date, config.data.history_seasons)
    records = provider.get_results(seasons)
    completed = {
        match_key(record.date, record.league, record.home, record.away)
        for record in records
    }
    fixtures = [
        f for f in raw_fixtures
        if match_key(f.date, f.league, f.home, f.away) not in completed
    ]

    # Baslamis maclari el (gunluk mod icin)
    cutoff = now_local(config.app.timezone) + timedelta(minutes=5)
    skipped_started = 0
    filtered_fixtures = []
    for fixture in fixtures:
        kickoff = kickoff_datetime(fixture.date, fixture.time, config.app.timezone)
        if kickoff is not None and kickoff <= cutoff:
            skipped_started += 1
            continue
        filtered_fixtures.append(fixture)

    # Ayni gun kullanilan maclari el
    used = _used_match_keys(conn, [target_date])
    before_used = len(filtered_fixtures)
    filtered_fixtures = [
        f for f in filtered_fixtures
        if match_key(f.date, f.league, f.home, f.away) not in used
    ]
    used_skipped = before_used - len(filtered_fixtures)

    # --- 2. Model ve tahmin ---
    state = load_state(
        state_path(config.app.cache_dir),
        logger,
        config_hash=_config_hash(config.model),
    )
    if state is None:
        models = {}
        seen: set[tuple[str, date, str, str]] = set()
    else:
        models = state.models
        seen = state.seen
        if not models and seen:
            seen = set()
    seen = update_models(models, records, config.model, seen)
    predictor = Predictor(models)

    predictions = []
    for fixture in filtered_fixtures:
        prediction = predictor.predict(fixture)
        if prediction is not None:
            predictions.append((fixture, prediction))

    # --- 3. Guvenilir tahminler ---
    reliable = [(f, p) for f, p in predictions if p.reliable]
    unreliable = [(f, p) for f, p in predictions if not p.reliable]

    # --- 4. Bloke piyasalar ---
    blocked = blocked_markets(
        config.app.cache_dir,
        config.model.calibration_min_ece,
        logger=logger,
    )

    # --- 5. Huni analizi (adim adim filtre) ---
    # Her adimda kac aday kalir
    funnel: list[tuple[str, int]] = []

    # Baslangic: tum (mac, piyasa) ciftleri
    all_pairs = []
    for fixture, prediction in reliable:
        for market in MARKETS:
            if market in blocked:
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
                if not config.odds.estimated_enabled:
                    continue
                estimated = estimate_odds(prediction, market, config.odds)
                if estimated is None:
                    continue
                odds = estimated
                odds_source = "tahmini"
                market_prob = None
            all_pairs.append((fixture, prediction, market, odds, odds_source, model_prob, market_prob))

    funnel.append(("Baslangic (guvenilir mac x piyasa)", len(all_pairs)))

    # min_odds
    step1 = [(f, p, m, o, os, mp, mpb) for (f, p, m, o, os, mp, mpb) in all_pairs if o >= filter_config.min_odds]
    funnel.append((f"min_odds >= {filter_config.min_odds}", len(step1)))

    # max_leg_odds
    step2 = [(f, p, m, o, os, mp, mpb) for (f, p, m, o, os, mp, mpb) in step1 if o <= filter_config.max_leg_odds]
    funnel.append((f"max_leg_odds <= {filter_config.max_leg_odds}", len(step2)))

    # p_final hesapla ve min_final_prob
    step3 = []
    for fixture, prediction, market, odds, odds_source, model_prob, market_prob in step2:
        if odds_source == "gercek" and market_prob is not None:
            p_final = filter_config.model_weight * model_prob + (1.0 - filter_config.model_weight) * market_prob
        else:
            p_final = model_prob
        if p_final >= filter_config.min_final_prob:
            step3.append((fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final))
    funnel.append((f"min_final_prob >= {filter_config.min_final_prob}", len(step3)))

    # min_value
    step4 = []
    for fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final in step3:
        if p_final * odds >= filter_config.min_value:
            step4.append((fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final))
    funnel.append((f"min_value >= {filter_config.min_value} (p*o)", len(step4)))

    # FAZ C: Tum modlarda |model-piyasa| <= max_model_market_diff filtresi
    step4_diff_all = []
    for item in step4:
        fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final = item
        if odds_source == "gercek" and market_prob is not None:
            if abs(model_prob - market_prob) <= filter_config.max_model_market_diff:
                step4_diff_all.append(item)
        else:
            step4_diff_all.append(item)
    funnel.append((f"|model-piyasa| <= {filter_config.max_model_market_diff}", len(step4_diff_all)))
    step4 = step4_diff_all

    # Guzel maclar modu ek filtreleri
    if getattr(filter_config, "guzel_maclar", False):
        step4_tier = [
            item for item in step4
            if item[0].league in filter_config.tier1_leagues
        ]
        funnel.append((f"Sadece Tier-1 ligler", len(step4_tier)))

        # |model-piyasa| <= 0.10 daha katı (guzel_maclar icin)
        step4_diff = [
            item for item in step4_tier
            if not (item[4] == "gercek" and item[6] is not None and abs(item[5] - item[6]) > 0.10)
        ]
        funnel.append((f"|model-piyasa| <= 0.10 (guzel_maclar)", len(step4_diff)))
        step4 = step4_diff

    # --- 6. Aday nesnelerine donustur ---
    candidates = []
    for fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final in step4:
        candidates.append(Candidate(
            league=fixture.league,
            league_name=league_name(fixture.league),
            match_date=fixture.date,
            kickoff=fixture.time,
            home=fixture.home,
            away=fixture.away,
            market=market,
            odds=odds,
            probability=float(p_final),
            value=round(p_final * odds, 4),
            reason=Predictor.reason(prediction, market, float(odds)),
            odds_source=odds_source,
            model_probability=float(model_prob),
            market_probability=market_prob,
        ))

    # --- 7. select_coupon simulasyonu ---
    selected = select_coupon(
        candidates,
        filter_config,
        mode=mode,
        allow_estimated=config.odds.allow_estimated_in_coupon,
    )

    # Hangi kisitlama ne kadar elendi?
    # Lig cesitliligi / max_legs_per_league
    league_counts = Counter(c.league for c in candidates)
    over_league = sum(max(0, cnt - filter_config.max_legs_per_league) for cnt in league_counts.values())

    # Toplam oran siniri
    over_odds = 0
    for c in candidates:
        if coupon_odds([c]) > filter_config.hard_max_total_odds:
            over_odds += 1

    # min_legs saglanamadi mi?
    min_legs_fail = len(selected) < filter_config.min_legs

    # --- 8. Piyasa bazinda kiriilim ---
    market_counter: Counter[str] = Counter()
    market_eliminated: Counter[str] = Counter()
    for fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final in step4:
        market_counter[market] += 1
    # Elenenler icin piyasa dagilimi
    all_markets_all = Counter()
    for fixture, prediction, market, odds, odds_source, model_prob, market_prob, p_final in step4:
        all_markets_all[market] += 1

    # Simdilik aday basina piyasa sayisi
    market_in_candidates = Counter(c.market for c in candidates)

    # --- 9. Buyuk mac bazinda kiriilim ---
    big_teams = set(filter_config.big_teams)
    big_match_candidates = []
    other_candidates = []
    for c in candidates:
        is_big = any(
            c.home.lower().startswith(t.lower()[:4]) or c.away.lower().startswith(t.lower()[:4])
            for t in big_teams
        )
        if is_big:
            big_match_candidates.append(c)
        else:
            other_candidates.append(c)

    # --- Rapor olustur ---
    lines = []
    lines.append("=" * 70)
    lines.append(f"KUPON TESHIS RAPORU  —  {target_date}  —  Mod: {mode}")
    lines.append("=" * 70)
    lines.append("")
    lines.append("HUNI ANALIZI (Adim Adim Filtreleme):")
    lines.append("-" * 70)
    for label, count in funnel:
        lines.append(f"  {label:<45} -> {count:>4} aday")
    lines.append("-" * 70)
    lines.append(f"  {'Secilen kupon':<45} -> {len(selected):>4} mac")
    lines.append("")

    if funnel[-1][1] == 0:
        lines.append("XXX Hic aday kalmadi. En cok eleyen filtre yukaridadir.")
    elif min_legs_fail:
        lines.append(f"XXX min_legs={filter_config.min_legs} saglanamadi (secilen: {len(selected)}).")
    else:
        lines.append("OK Kupon olusturulabilir.")

    lines.append("")
    lines.append("DETAYLAR:")
    lines.append(f"  Toplam fikstur (ham):           {len(raw_fixtures)}")
    lines.append(f"  Tamamlanmis mac elendi:        {len(raw_fixtures) - len(fixtures)}")
    lines.append(f"  Baslamis mac atlandi:          {skipped_started}")
    lines.append(f"  Ayni gun kullanilan mac elendi: {used_skipped}")
    lines.append(f"  Kalan mac:                     {len(filtered_fixtures)}")
    lines.append(f"  Guvenilir tahmin:              {len(reliable)}")
    lines.append(f"  Guvenilmez tahmin:             {len(unreliable)}")
    if unreliable:
        lines.append("  Guvenilmez nedenleri:")
        reasons = Counter(p.reliability_note for _, p in unreliable)
        for reason, cnt in reasons.most_common(5):
            lines.append(f"    - {reason}: {cnt}")

    lines.append("")
    lines.append(f"  Bloke piyasa (kalibrasyon):    {len(blocked)} ({', '.join(sorted(blocked)) if blocked else 'yok'})")
    lines.append("")

    lines.append("PIYASA BAZINDA ADAY DAGILIMI (son filtre sonrasi):")
    if market_in_candidates:
        for market, cnt in sorted(market_in_candidates.items(), key=lambda x: -x[1]):
            from .markets import MARKET_LABELS
            lines.append(f"  {market:<12} ({MARKET_LABELS.get(market, market)[:35]:<35}) : {cnt}")
    else:
        lines.append("  (yok)")

    lines.append("")
    lines.append("BUYUK MAC ANALIZI:")
    if big_match_candidates:
        big_by_match = Counter()
        for c in big_match_candidates:
            big_by_match[(c.league, c.home, c.away)] += 1
        for (league, home, away), cnt in big_by_match.most_common(10):
            lines.append(f"  {league}  {home} - {away}: {cnt} aday")
    else:
        lines.append("  Bu modda buyuk mac adayi yok.")

    if other_candidates:
        lines.append(f"  Diger maclardan: {len(other_candidates)} aday")

    # FAZ C: Guzel maclar modu icin ek detaylar
    if getattr(filter_config, "guzel_maclar", False):
        lines.append("")
        lines.append("GUZEL MACLAR MODU DETAYLARI:")
        # Guzel mac adaylari
        guzel_mac_adaylar = [c for c in candidates if _is_guzel_mac(c, filter_config)]
        lines.append(f"  Guzel mac aday sayisi: {len(guzel_mac_adaylar)} (min gerekli: {filter_config.guzel_maclar_min_guzel_mac})")
        if guzel_mac_adaylar:
            for c in guzel_mac_adaylar[:10]:
                conf = c.confidence_score
                lines.append(f"    {c.league} {c.home} - {c.away} [{c.market}] odds={c.odds:.2f} conf={conf:.3f}")
        
        # Elenen buyuk maclar icin nedenler
        big_match_eliminated = []
        for c in candidates:
            if c.league in filter_config.tier1_leagues:
                # Buyuk mac mi kontrol et (derbi veya iki populer takim)
                is_derby = _is_derby(c.home, c.away, filter_config)
                home_is_big = any(
                    c.home.lower().startswith(t.lower()[:4]) or c.away.lower().startswith(t.lower()[:4])
                    for t in filter_config.big_teams
                )
                # Daha dogru kontrol
                home_is_big2 = any(teams_match(c.home, t, threshold=88.0)[0] for t in filter_config.big_teams)
                away_is_big2 = any(teams_match(c.away, t, threshold=88.0)[0] for t in filter_config.big_teams)
                
                if is_derby or (home_is_big2 and away_is_big2):
                    reason = _elimination_reason(c, filter_config)
                    if reason:
                        big_match_eliminated.append((c, reason))
        
        if big_match_eliminated:
            lines.append(f"  Elenen buyuk maclar ({len(big_match_eliminated)}):")
            for c, reason in big_match_eliminated[:10]:
                lines.append(f"    {c.league} {c.home} - {c.away} [{c.market}]: {reason}")
        else:
            lines.append("  Elenen buyuk mac yok.")

    lines.append("")
    lines.append("LIG DAGILIMI (adaylarda):")
    for league, cnt in league_counts.most_common():
        tier = "T1" if league in filter_config.tier1_leagues else ("T2" if league in filter_config.tier2_leagues else "?")
        lines.append(f"  {league} [{tier}]: {cnt} aday")

    if over_league:
        lines.append(f"  UYARI: max_legs_per_league={filter_config.max_legs_per_league} asi: {over_league} aday elendi")

    if over_odds:
        lines.append(f"  UYARI: hard_max_total_odds={filter_config.hard_max_total_odds} asi (tek bacak): {over_odds} aday")

    lines.append("")
    lines.append("=" * 70)

    return "\n".join(lines)
