"""Anahtarsiz yedek sonuc kaynaklari (ESPN + TheSportsDB).

Birincil football-data.co.uk CSV'si bir maci henuz icermiyorsa, sadece
ilgili lig/tarih icin bu kaynaklar denenir. Hicbir ucretli API kullanilmaz.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Iterable

import requests

from ..config import Config
from ..teams import teams_match
from .base import MatchRecord

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

ESPN_SLUGS: dict[str, str] = {
    "E0": "eng.1",
    "E1": "eng.2",
    "D1": "ger.1",
    "D2": "ger.2",
    "I1": "ita.1",
    "I2": "ita.2",
    "SP1": "esp.1",
    "SP2": "esp.2",
    "F1": "fra.1",
    "F2": "fra.2",
    "N1": "ned.1",
    "B1": "bel.1",
    "P1": "por.1",
    "T1": "tur.1",
    "G1": "gre.1",
}

ESPN_SCOREBOARD = (
    "https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
)
THESPORTSDB_DAY = "https://www.thesportsdb.com/api/v1/json/123/eventsday.php"


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": BROWSER_UA,
            "Accept": "application/json,text/plain,*/*",
        }
    )
    return session


def _int_score(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _parse_espn_event(event: dict, league: str, timezone) -> MatchRecord | None:
    competitions = event.get("competitions") or []
    if not competitions:
        return None
    competition = competitions[0]
    status = (competition.get("status") or {}).get("type") or {}
    if not status.get("completed"):
        return None
    competitors = competition.get("competitors") or []
    home = next((item for item in competitors if item.get("homeAway") == "home"), None)
    away = next((item for item in competitors if item.get("homeAway") == "away"), None)
    if not home or not away:
        return None
    home_goals = _int_score(home.get("score"))
    away_goals = _int_score(away.get("score"))
    if home_goals is None or away_goals is None:
        return None

    home_ht = away_ht = None
    home_lines = home.get("linescores") or []
    away_lines = away.get("linescores") or []
    if home_lines:
        home_ht = _int_score((home_lines[0] or {}).get("value"))
    if away_lines:
        away_ht = _int_score((away_lines[0] or {}).get("value"))

    try:
        kickoff = datetime.fromisoformat(str(event.get("date", "")).replace("Z", "+00:00"))
        match_date = kickoff.astimezone(timezone).date()
    except ValueError:
        return None

    home_name = str((home.get("team") or {}).get("displayName", "")).strip()
    away_name = str((away.get("team") or {}).get("displayName", "")).strip()
    if not home_name or not away_name:
        return None

    return MatchRecord(
        date=match_date,
        league=league,
        home=home_name,
        away=away_name,
        home_goals=home_goals,
        away_goals=away_goals,
        home_goals_ht=home_ht,
        away_goals_ht=away_ht,
        status="finished",
    )


def fetch_espn_results(
    leagues: Iterable[str],
    dates: Iterable[date],
    config: Config,
    logger: logging.Logger | None = None,
) -> list[MatchRecord]:
    log = logger or logging.getLogger("kuponbot.espn")
    records: list[MatchRecord] = []
    session = _session()
    timeout = max(5, int(config.data.timeout_seconds))
    for league in sorted(set(leagues)):
        slug = ESPN_SLUGS.get(league)
        if not slug:
            continue
        for match_date in sorted(set(dates)):
            url = ESPN_SCOREBOARD.format(slug=slug)
            try:
                response = session.get(
                    url,
                    params={"dates": match_date.strftime("%Y%m%d")},
                    timeout=timeout,
                )
                if response.status_code != 200:
                    log.debug("ESPN HTTP %s: %s", response.status_code, url)
                    continue
                payload = response.json()
            except (requests.RequestException, ValueError) as exc:
                log.debug("ESPN istegi basarisiz: %s (%s)", url, exc)
                continue
            for event in payload.get("events") or []:
                record = _parse_espn_event(event, league, _timezone(config))
                if record is not None:
                    records.append(record)
    return records


def fetch_thesportsdb_results(
    dates: Iterable[date],
    league: str,
    teams: Iterable[str],
    config: Config,
    logger: logging.Logger | None = None,
) -> list[MatchRecord]:
    """Tek bir secim icin TheSportsDB gunluk futbol olaylarini tarar."""
    log = logger or logging.getLogger("kuponbot.thesportsdb")
    wanted = [team for team in teams if team]
    if not wanted:
        return []
    records: list[MatchRecord] = []
    session = _session()
    timeout = max(5, int(config.data.timeout_seconds))
    for match_date in sorted(set(dates)):
        try:
            response = session.get(
                THESPORTSDB_DAY,
                params={"d": match_date.isoformat(), "s": "Soccer"},
                timeout=timeout,
            )
            if response.status_code != 200:
                continue
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            log.debug("TheSportsDB istegi basarisiz: %s", exc)
            continue
        for event in payload.get("events") or []:
            home = str(event.get("strHomeTeam") or "").strip()
            away = str(event.get("strAwayTeam") or "").strip()
            if not home or not away:
                continue
            if not all(
                teams_match(team, home, threshold=80.0)[0]
                or teams_match(team, away, threshold=80.0)[0]
                for team in wanted
            ):
                continue
            home_goals = _int_score(event.get("intHomeScore"))
            away_goals = _int_score(event.get("intAwayScore"))
            if home_goals is None or away_goals is None:
                continue
            try:
                event_date = date.fromisoformat(str(event.get("dateEvent")))
            except ValueError:
                event_date = match_date
            records.append(
                MatchRecord(
                    date=event_date,
                    league=league,
                    home=home,
                    away=away,
                    home_goals=home_goals,
                    away_goals=away_goals,
                    status="finished",
                )
            )
    return records


def fallback_dates(target: date, window_days: int) -> list[date]:
    return [target + timedelta(days=offset) for offset in range(-window_days, window_days + 1)]


def _timezone(config: Config):
    from zoneinfo import ZoneInfo

    return ZoneInfo(config.app.timezone)
