"""football-data.co.uk ucretsiz CSV saglayicisi.

API anahtari, abonelik veya kota yoktur. Kaynak gunluk/haftalik CSV
dosyalari yayinlar. Bu sinif dosyalari disk cache uzerinden indirir.

Kapsanan oranlar: MS1, MS2 ve 2.5 Ust. KG Var ile takim toplam oranlari
bu kaynakta bulunmadigi icin modelde olasilik uretilir ama otomatik kupon
seciminde kullanilmaz (bkz. README).
"""

from __future__ import annotations

import io
import logging
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Any, Sequence

import pandas as pd

from ..config import Config
from ..leagues import league_name
from ..utils import normalize_team, parse_time, season_code, today_local
from .base import Fixture, MatchRecord
from .cache import DataError, DiskCache

BASE_URL = "https://www.football-data.co.uk"
FIXTURES_URL = f"{BASE_URL}/fixtures.csv"
SEASON_URL = BASE_URL + "/mmz4281/{season}/{division}.csv"


class FootballDataUkProvider:
    def __init__(
        self,
        config: Config,
        logger: logging.Logger | None = None,
        cancel_event=None,
    ) -> None:
        self.config = config
        self.logger = logger or logging.getLogger("kuponbot.data")
        self.cancel_event = cancel_event
        self.cache = DiskCache(
            config.app.cache_dir,
            delay_seconds=config.data.request_delay_seconds,
            timeout_seconds=config.data.timeout_seconds,
            logger=self.logger,
            retries=config.data.retries,
            cancel_event=cancel_event,
        )

    # ------------------------------------------------------------------ okuma
    @staticmethod
    def _decode_csv(content: bytes) -> str:
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                continue
        return content.decode("utf-8", errors="replace")

    def _read_csv(self, content: bytes, source: str) -> pd.DataFrame:
        text = self._decode_csv(content)
        try:
            frame = pd.read_csv(io.StringIO(text), low_memory=False)
        except Exception as exc:
            raise DataError(f"CSV okunamadi: {source} ({exc})") from exc
        if frame.empty:
            raise DataError(f"CSV bos: {source}")
        return frame

    @staticmethod
    def _parse_dates(series: pd.Series) -> pd.Series:
        dates = pd.to_datetime(series, dayfirst=True, errors="coerce")
        if dates.isna().all():
            dates = pd.to_datetime(series, format="%d/%m/%Y", errors="coerce")
        return dates

    @staticmethod
    def _number(value: Any) -> float | None:
        try:
            if value is None or pd.isna(value):
                return None
            number = float(value)
            if math.isfinite(number) and number > 1.0:
                return round(number, 4)
        except (TypeError, ValueError):
            return None
        return None

    def _odds(self, row: dict[str, Any], *, closing: bool = False) -> dict[str, float]:
        """B365 -> Pinnacle -> ortalama sirasiyla oranlari secer.

        Gecmis sonuclarda mumkunse kapanis oranlari kullanilir; boylece
        backtest "kapanis orani" iddiasiyla tutarli olur. Eski sezonlarda
        kapanis kolonlari yoksa opening/ortalama oranlara dusulur.
        """
        odds: dict[str, float] = {}
        if closing:
            home = (
                self._number(row.get("B365CH"))
                or self._number(row.get("PSCH"))
                or self._number(row.get("AvgCH"))
                or self._number(row.get("B365H"))
                or self._number(row.get("PSH"))
                or self._number(row.get("AvgH"))
            )
            draw = (
                self._number(row.get("B365CD"))
                or self._number(row.get("PSCD"))
                or self._number(row.get("AvgCD"))
                or self._number(row.get("B365D"))
                or self._number(row.get("PSD"))
                or self._number(row.get("AvgD"))
            )
            away = (
                self._number(row.get("B365CA"))
                or self._number(row.get("PSCA"))
                or self._number(row.get("AvgCA"))
                or self._number(row.get("B365A"))
                or self._number(row.get("PSA"))
                or self._number(row.get("AvgA"))
            )
            over = (
                self._number(row.get("B365C>2.5"))
                or self._number(row.get("AvgC>2.5"))
                or self._number(row.get("MaxC>2.5"))
                or self._number(row.get("B365>2.5"))
                or self._number(row.get("P>2.5"))
                or self._number(row.get("Avg>2.5"))
            )
            under = (
                self._number(row.get("B365C<2.5"))
                or self._number(row.get("AvgC<2.5"))
                or self._number(row.get("MaxC<2.5"))
                or self._number(row.get("B365<2.5"))
                or self._number(row.get("P<2.5"))
                or self._number(row.get("Avg<2.5"))
            )
        else:
            home = self._number(row.get("B365H")) or self._number(row.get("PSH")) or self._number(row.get("AvgH"))
            draw = self._number(row.get("B365D")) or self._number(row.get("PSD")) or self._number(row.get("AvgD"))
            away = self._number(row.get("B365A")) or self._number(row.get("PSA")) or self._number(row.get("AvgA"))
            over = (
                self._number(row.get("B365>2.5"))
                or self._number(row.get("P>2.5"))
                or self._number(row.get("Avg>2.5"))
            )
            under = (
                self._number(row.get("B365<2.5"))
                or self._number(row.get("P<2.5"))
                or self._number(row.get("Avg<2.5"))
            )
        if home is not None:
            odds["MS1"] = home
        if draw is not None:
            odds["MSX"] = draw
        if away is not None:
            odds["MS2"] = away
        if over is not None:
            odds["O25"] = over
        if under is not None:
            odds["U25"] = under
        return odds

    # --------------------------------------------------------------- public
    def get_fixtures(self, *, force_refresh: bool = False) -> list[Fixture]:
        content = self.cache.get(
            "fixtures.csv",
            FIXTURES_URL,
            ttl_hours=0 if force_refresh else self.config.data.fixtures_ttl_hours,
        )
        frame = self._read_csv(content, "fixtures.csv")

        required = {"Div", "Date", "HomeTeam", "AwayTeam"}
        missing = required.difference(frame.columns)
        if missing:
            raise DataError(f"fixtures.csv beklenen kolonlari icermiyor: {sorted(missing)}")

        frame = frame.copy()
        frame["Div"] = frame["Div"].astype(str).str.upper().str.strip()
        frame = frame[frame["Div"].isin(self.config.data.leagues)]
        frame["_date"] = self._parse_dates(frame["Date"])
        frame = frame[frame["_date"].notna()]
        frame = frame.drop_duplicates(subset=["Div", "Date", "HomeTeam", "AwayTeam"])

        fixtures: list[Fixture] = []
        for row in frame.to_dict("records"):
            match_date = row["_date"]
            if pd.isna(match_date):
                continue
            home = str(row.get("HomeTeam", "")).strip()
            away = str(row.get("AwayTeam", "")).strip()
            if not home or not away:
                continue
            kickoff_raw = row.get("Time")
            kickoff = None if kickoff_raw is None or pd.isna(kickoff_raw) else str(kickoff_raw).strip()
            fixtures.append(
                Fixture(
                    date=match_date.date(),
                    time=kickoff,
                    league=str(row["Div"]),
                    home=home,
                    away=away,
                    odds=self._odds(row),
                )
            )

        fixtures.sort(key=lambda item: (item.date, item.time or "99:99", item.league, item.home))
        self.logger.info("fixtures.csv: %d mac (filtre sonrasi)", len(fixtures))
        return fixtures

    def get_results(
        self,
        season_codes: Sequence[str],
        *,
        force_refresh: bool = False,
        leagues: Sequence[str] | None = None,
    ) -> list[MatchRecord]:
        current_season = season_code(today_local(self.config.app.timezone))
        records: list[MatchRecord] = []
        seen: set[tuple[date, str, str, str]] = set()
        divisions = (
            [code for code in self.config.data.leagues if code in set(leagues)]
            if leagues is not None
            else list(self.config.data.leagues)
        )

        tasks: list[tuple[str, str, str, str, float]] = []
        for season in season_codes:
            is_current = season == current_season
            if is_current:
                ttl = 0.0 if force_refresh else self.config.data.season_ttl_hours
            elif self.config.data.static_season_no_refresh:
                # Gecmis sezon CSV'leri statiktir; cache varsa bir daha indirilmez.
                ttl = 10**9
            else:
                ttl = max(24.0 * 7, self.config.data.season_ttl_hours)
                if force_refresh:
                    ttl = 0.0
            for division in divisions:
                url = SEASON_URL.format(season=season, division=division)
                key = f"results_{season}_{division}.csv"
                tasks.append((season, division, key, url, ttl))

        if not tasks:
            return records

        def fetch(task: tuple[str, str, str, str, float]):
            season, division, key, url, ttl = task
            try:
                return season, division, key, self.cache.get(key, url, ttl_hours=ttl), None
            except DataError as exc:
                return season, division, key, None, exc

        workers = max(1, min(self.config.data.max_workers, len(tasks)))
        results: list[tuple[str, str, str, bytes, None] | tuple[str, str, str, None, Exception]] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(fetch, task) for task in tasks]
            for future in as_completed(futures):
                results.append(future.result())

        for season, division, key, content, error in results:
            if error is not None or content is None:
                self.logger.warning("Sezon dosyasi atlandi: %s (%s)", key, error)
                continue
            try:
                frame = self._read_csv(content, f"{season}/{division}")
            except DataError as exc:
                self.logger.warning("Sezon dosyasi atlandi: %s (%s)", key, exc)
                continue

            if not {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(frame.columns):
                self.logger.warning("Beklenen kolonlar yok, atlandi: %s", key)
                continue

            frame = frame.copy()
            frame["_date"] = self._parse_dates(frame["Date"])
            frame = frame[frame["_date"].notna()]
            frame = frame[frame["FTHG"].notna() & frame["FTAG"].notna()]

            for row in frame.to_dict("records"):
                match_date = row["_date"]
                if pd.isna(match_date):
                    continue
                home = str(row.get("HomeTeam", "")).strip()
                away = str(row.get("AwayTeam", "")).strip()
                if not home or not away:
                    continue
                try:
                    home_goals = int(float(row["FTHG"]))
                    away_goals = int(float(row["FTAG"]))
                except (TypeError, ValueError):
                    continue
                key_tuple = (match_date.date(), division, normalize_team(home), normalize_team(away))
                if key_tuple in seen:
                    continue
                seen.add(key_tuple)

                home_ht = away_ht = None
                try:
                    if row.get("HTHG") is not None and not pd.isna(row.get("HTHG")):
                        candidate = int(float(row["HTHG"]))
                        if 0 <= candidate <= home_goals:
                            home_ht = candidate
                    if row.get("HTAG") is not None and not pd.isna(row.get("HTAG")):
                        candidate = int(float(row["HTAG"]))
                        if 0 <= candidate <= away_goals:
                            away_ht = candidate
                except (TypeError, ValueError):
                    home_ht = away_ht = None

                records.append(
                    MatchRecord(
                        date=match_date.date(),
                        league=division,
                        home=home,
                        away=away,
                        home_goals=home_goals,
                        away_goals=away_goals,
                        odds=self._odds(row, closing=True),
                        home_goals_ht=home_ht,
                        away_goals_ht=away_ht,
                        status="finished",
                    )
                )

        records.sort(key=lambda item: (item.date, item.league, item.home, item.away))
        self.logger.info("Toplam %d tamamlanmis mac yuklendi", len(records))
        return records


def fixture_display_name(fixture: Fixture) -> str:
    """UI/log icin okunabilir mac adi."""
    return f"{fixture.home} - {fixture.away} ({league_name(fixture.league)})"


def parse_fixture_time(value: str | None):
    """Geriye donuk uyumluluk icin ince sarmalayici."""
    return parse_time(value)
