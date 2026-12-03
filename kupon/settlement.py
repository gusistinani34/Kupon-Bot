"""Mac sonuclarini cekip secimleri ve kuponlari sonuclandirir.

Kurallar:
- Her secim: tuttu / yatti / beklemede / iptal(ertelendi).
- Kupon, tum secimler tutarsa kazanir; biri yatarsa kaybeder.
- Iptal/ertelenen secimde oran 1 kabul edilir.
- Ayni kupon iki kez odeme almaz (idempotent).
"""

from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from .config import Config
from .data.base import FootballDataProvider, MatchRecord
from .data.cache import DataError
from .data.fallback_results import (
    fallback_dates,
    fetch_espn_results,
    fetch_thesportsdb_results,
)
from .db import (
    get_pending_coupons,
    get_selections_for_coupon,
    log_event,
    settle_coupon,
    update_predictions_result,
    update_selection_note,
    update_selection_result,
)
from .markets import market_won
from .teams import teams_match
from .utils import (
    iso_now,
    normalize_team,
    previous_season_code,
    round_money,
    season_code,
    today_local,
)


@dataclass
class SettleSummary:
    coupons_checked: int = 0
    coupons_settled: int = 0
    selections_settled: int = 0
    won: int = 0
    lost: int = 0
    void: int = 0
    pending: int = 0
    messages: list[str] = field(default_factory=list)


def _find_match(
    candidates: list[MatchRecord],
    target_date: date,
    window_days: int,
    home: str,
    away: str,
    *,
    threshold: float = 92.0,
    ambiguous_threshold: float = 80.0,
) -> tuple[MatchRecord | None, str]:
    """Tarih + takim benzerligi ile eslestirir; belirsizde otomatik kabul etmez."""
    best: MatchRecord | None = None
    best_key: tuple[float, int] | None = None
    ambiguous: MatchRecord | None = None
    ambiguous_score = 0.0
    for record in candidates:
        delta = abs((record.date - target_date).days)
        if delta > window_days:
            continue
        home_ok, home_score = teams_match(home, record.home, threshold=ambiguous_threshold)
        away_ok, away_score = teams_match(away, record.away, threshold=ambiguous_threshold)
        if not home_ok or not away_ok:
            continue
        score = min(home_score, away_score)
        if score < threshold:
            if score > ambiguous_score:
                ambiguous = record
                ambiguous_score = score
            continue
        key = (score, -delta)
        if best_key is None or key > best_key:
            best = record
            best_key = key
    if best is not None:
        return best, ""
    if ambiguous is not None:
        return None, f"Takim eslesmesi belirsiz (skor {ambiguous_score:.0f}); otomatik kabul edilmedi"
    return None, "Mac sonucu bulunamadi"


def _product(values) -> float:
    product = 1.0
    for value in values:
        product *= float(value)
    return product


def finalize_coupon(
    conn: sqlite3.Connection,
    coupon_id: int,
    now_text: str,
) -> str | None:
    """Tum bacaklari sonuclanmis kuponu kapatir; hazir degilse None doner."""
    coupon = conn.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    if coupon is None or coupon["status"] != "pending":
        return None
    legs = get_selections_for_coupon(conn, coupon_id)
    statuses = [leg["status"] for leg in legs]
    if any(status == "pending" for status in statuses):
        return None

    if any(status == "lost" for status in statuses):
        coupon_status = "lost"
        payout = 0.0
        effective_odds = _product(
            leg["odds"] for leg in legs if leg["status"] != "void"
        )
        note = "Kupon kaybetti"
    else:
        won_legs = [leg for leg in legs if leg["status"] == "won"]
        if not won_legs:
            coupon_status = "void"
            payout = round_money(float(coupon["stake"]))
            effective_odds = 1.0
            note = "Tum secimler iptal; bahis iade edildi"
        else:
            coupon_status = "won"
            effective_odds = _product(leg["odds"] for leg in won_legs)
            payout = round_money(float(coupon["stake"]) * effective_odds)
            note = "Kupon kazandi"

    settled = settle_coupon(
        conn,
        coupon_id,
        status=coupon_status,
        settled_odds=round(effective_odds, 4),
        payout=payout,
        settled_at=now_text,
        note=note,
    )
    if not settled:
        return None
    label = {"won": "kazandi", "lost": "kaybetti", "void": "iptal"}[coupon_status]
    return f"Kupon #{coupon_id} {label}; odeme {payout:.2f} TL."


def _fallback_allowed(provider: FootballDataProvider, explicit: bool | None) -> bool:
    if explicit is not None:
        return explicit
    return provider.__class__.__module__.endswith("football_data_uk")


def settle_pending(
    conn: sqlite3.Connection,
    config: Config,
    provider: FootballDataProvider,
    logger: logging.Logger | None = None,
    *,
    today_date: date | None = None,
    force_refresh: bool = False,
    allow_fallback: bool | None = None,
) -> SettleSummary:
    logger = logger or logging.getLogger("kuponbot.settle")
    today_date = today_date or today_local(config.app.timezone)
    now_text = iso_now(config.app.timezone)
    summary = SettleSummary()

    pending_coupons = get_pending_coupons(conn)
    pending_rows = conn.execute(
        """
        SELECT s.*, c.status AS coupon_status
        FROM selections s
        JOIN coupons c ON c.id = s.coupon_id
        WHERE s.status = 'pending'
        ORDER BY s.coupon_id, s.match_date, s.id
        """
    ).fetchall()

    coupon_ids = {int(coupon["id"]) for coupon in pending_coupons}
    summary.coupons_checked = len(coupon_ids)

    if not pending_coupons and not pending_rows:
        summary.messages.append("Bekleyen kupon/secim yok.")
        return summary

    seasons: set[str] = set()
    pending_leagues: set[str] = set()
    for row in pending_rows:
        code = season_code(date.fromisoformat(row["match_date"]))
        seasons.add(code)
        seasons.add(previous_season_code(code))
        pending_leagues.add(str(row["league"]))

    records: list[MatchRecord] = []
    if seasons:
        try:
            if force_refresh:
                try:
                    records = provider.get_results(
                        sorted(seasons),
                        force_refresh=True,
                        leagues=sorted(pending_leagues),
                    )
                except TypeError:
                    try:
                        records = provider.get_results(
                            sorted(seasons), force_refresh=True
                        )
                    except TypeError:
                        records = provider.get_results(sorted(seasons))
            else:
                try:
                    records = provider.get_results(
                        sorted(seasons), leagues=sorted(pending_leagues)
                    )
                except TypeError:
                    records = provider.get_results(sorted(seasons))
        except DataError as exc:
            message = f"Sonuc verisi alinamadi: {exc}"
            log_event(conn, now_text, "ERROR", "settle", message)
            logger.error(message)
            summary.messages.append(message)

    index: dict[str, list[MatchRecord]] = defaultdict(list)

    def add_records(new_records: list[MatchRecord]) -> None:
        for record in new_records:
            if record.status != "finished":
                continue
            index[record.league].append(record)

    def lookup(row) -> tuple[MatchRecord | None, str]:
        leg_date = date.fromisoformat(row["match_date"])
        return _find_match(
            index.get(str(row["league"]), []),
            leg_date,
            config.settlement.match_window_days,
            str(row["home_team"]),
            str(row["away_team"]),
            threshold=config.settlement.fuzzy_threshold,
            ambiguous_threshold=config.settlement.fuzzy_ambiguous_threshold,
        )

    add_records(records)
    matched: dict[int, MatchRecord] = {}
    unresolved: list[tuple[object, str]] = []
    for row in pending_rows:
        match, note = lookup(row)
        if match is not None:
            matched[int(row["id"])] = match
        else:
            unresolved.append((row, note))

    fallback_allowed = True
    if unresolved and fallback_allowed:
        dates: set[date] = set()
        leagues: set[str] = set()
        for row, _ in unresolved:
            leg_date = date.fromisoformat(row["match_date"])
            dates.update(fallback_dates(leg_date, config.settlement.match_window_days))
            leagues.add(str(row["league"]))
        try:
            extra = fetch_espn_results(leagues, dates, config, logger)
        except Exception as exc:  # pragma: no cover - ag hatasi
            logger.debug("ESPN yedek kaynagi basarisiz: %s", exc)
            extra = []
        if extra:
            add_records(extra)
            retry: list[tuple[object, str]] = []
            for row, note in unresolved:
                match, new_note = lookup(row)
                if match is not None:
                    matched[int(row["id"])] = match
                else:
                    retry.append((row, new_note or note))
            unresolved = retry

        still_unresolved: list[tuple[object, str]] = []
        for row, note in unresolved:
            leg_date = date.fromisoformat(row["match_date"])
            try:
                extra = fetch_thesportsdb_results(
                    fallback_dates(leg_date, config.settlement.match_window_days),
                    str(row["league"]),
                    [str(row["home_team"]), str(row["away_team"])],
                    config,
                    logger,
                )
            except Exception as exc:  # pragma: no cover - ag hatasi
                logger.debug("TheSportsDB yedek kaynagi basarisiz: %s", exc)
                extra = []
            if extra:
                add_records(extra)
                match, new_note = lookup(row)
                if match is not None:
                    matched[int(row["id"])] = match
                    continue
                note = new_note or note
            still_unresolved.append((row, note))
        unresolved = still_unresolved

    for row in pending_rows:
        selection_id = int(row["id"])
        leg_date = date.fromisoformat(row["match_date"])
        match = matched.get(selection_id)
        if match is not None:
            won = market_won(
                row["market"],
                match.home_goals,
                match.away_goals,
                match.home_goals_ht,
                match.away_goals_ht,
            )
            if won is None:
                update_selection_note(
                    conn,
                    selection_id,
                    "Yari skoru eksik; piyasa sonucu hesaplanamadi",
                )
                continue
            score = f"{match.home_goals}-{match.away_goals}"
            if match.home_goals_ht is not None and match.away_goals_ht is not None:
                score += f" (IY {match.home_goals_ht}-{match.away_goals_ht})"
            status = "won" if won else "lost"
            update_selection_result(
                conn,
                selection_id,
                status=status,
                actual_score=score,
                settled_at=now_text,
            )
            update_predictions_result(
                conn,
                match_date=str(row["match_date"]),
                league=str(row["league"]),
                home_team=str(row["home_team"]),
                away_team=str(row["away_team"]),
                home_goals=match.home_goals,
                away_goals=match.away_goals,
                home_goals_ht=match.home_goals_ht,
                away_goals_ht=match.away_goals_ht,
                settled_at=now_text,
            )
            summary.selections_settled += 1
            if won:
                summary.won += 1
            else:
                summary.lost += 1
        else:
            days_passed = (today_date - leg_date).days
            if days_passed >= config.settlement.void_after_days:
                fallback_note = "; iki yedek kaynaga da denenmedi, eslesmedi" if fallback_allowed else ""
                update_selection_result(
                    conn,
                    selection_id,
                    status="void",
                    actual_score=None,
                    settled_at=now_text,
                    result_note=f"{note}{fallback_note}; {days_passed} gun gecti, iptal sayildi",
                )
                summary.selections_settled += 1
                summary.void += 1
            else:
                control = now_text[11:16] if len(now_text) >= 16 else now_text
                update_selection_note(
                    conn,
                    selection_id,
                    f"{note} (son kontrol {control})",
                )

    for coupon in pending_coupons:
        coupon_id = int(coupon["id"])
        message = finalize_coupon(conn, coupon_id, now_text)
        if message:
            summary.coupons_settled += 1
            summary.messages.append(message)
            log_event(conn, now_text, "INFO", "settle", message)
            logger.info(message)

    row = conn.execute(
        "SELECT COUNT(*) AS total FROM selections WHERE status = 'pending'"
    ).fetchone()
    summary.pending = int(row["total"])
    return summary
