"""Tarih, saat, sezon kodu ve takim adi normalizasyonu yardimcilari."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

_TR_MAP = str.maketrans(
    {
        "ı": "i",
        "İ": "i",
        "ş": "s",
        "Ş": "s",
        "ğ": "g",
        "Ğ": "g",
        "ü": "u",
        "Ü": "u",
        "ö": "o",
        "Ö": "o",
        "ç": "c",
        "Ç": "c",
    }
)


def now_local(tz: str) -> datetime:
    """Verilen saat diliminde su anki zamani dondurur."""
    return datetime.now(ZoneInfo(tz))


def today_local(tz: str) -> date:
    """Verilen saat diliminde bugunun tarihini dondurur."""
    return now_local(tz).date()


def iso_now(tz: str) -> str:
    """DB'ye yazilacak ISO-8601 zaman damgasi."""
    return now_local(tz).isoformat(timespec="seconds")


def parse_date(value: str) -> date:
    """YYYY-MM-DD formatindaki tarihi parse eder."""
    return datetime.strptime(value, "%Y-%m-%d").date()


def parse_time(value: str | None) -> time | None:
    """HH:MM formatindaki saat bilgisini parse eder; bos/gecersizse None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat"}:
        return None
    match = re.match(r"^(\d{1,2})[:.](\d{2})", text)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return time(hour=hour, minute=minute)
    return None


def kickoff_datetime(match_date: date, kickoff: str | None, tz: str) -> datetime | None:
    """Tarih + saat bilgisinden saat dilimli kickoff zamani uretir."""
    parsed = parse_time(kickoff)
    if parsed is None:
        return None
    return datetime.combine(match_date, parsed, tzinfo=ZoneInfo(tz))


def season_code(value: date) -> str:
    """Temmuz-Haziran sezonunu football-data koduna cevirir (ornek: 2627)."""
    start_year = value.year if value.month >= 7 else value.year - 1
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def previous_season_code(code: str) -> str:
    """Bir onceki sezon kodunu dondurur (ornek: 2627 -> 2526)."""
    start_year = 2000 + int(code[:2])
    previous = start_year - 1
    return f"{previous % 100:02d}{(previous + 1) % 100:02d}"


def recent_season_codes(value: date, count: int) -> list[str]:
    """Icinde bulunulan sezondan geriye dogru sezon kodlari uretir."""
    codes = [season_code(value)]
    for _ in range(max(0, count - 1)):
        codes.append(previous_season_code(codes[-1]))
    return codes


def normalize_team(name: str) -> str:
    """Takim adlarini karsilastirmak icin sade ASCII forma cevirir."""
    text = str(name).translate(_TR_MAP)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def match_key(match_date: date, league: str, home: str, away: str) -> tuple[date, str, str, str]:
    """Maclari karsilastirmak icin normalize edilmis anahtar."""
    return (match_date, league, normalize_team(home), normalize_team(away))


def round_money(value: float) -> float:
    """Para tutarlarini 2 ondalik basamaga yuvarlar."""
    return round(float(value) + 1e-9, 2)


def date_range_days(value: date, days: int) -> list[date]:
    """Bir tarihin etrafindaki gunleri dondurur (karsilastirma icin)."""
    return [value + timedelta(days=offset) for offset in range(-days, days + 1)]
