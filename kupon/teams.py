"""Takim adi normalizasyonu, alias tablosu ve yuksek esikli fuzzy eslesme.

Kural: belirsiz eslesme otomatik kabul edilmez. Eşik altindaki durumlar
"eslesmedi" veya "belirsiz" olarak raporlanir.
"""

from __future__ import annotations

import tomllib
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from .config import PROJECT_ROOT
from .utils import normalize_team

try:  # opsiyonel hizlandirici; yoksa difflib kullanilir
    from rapidfuzz import fuzz as _rapid_fuzz  # type: ignore
except Exception:  # pragma: no cover - ortamda rapidfuzz yoksa
    _rapid_fuzz = None

ALIASES_PATH = PROJECT_ROOT / "team_aliases.toml"


@lru_cache(maxsize=1)
def _alias_map(path: str | None = None) -> dict[str, str]:
    candidate = Path(path) if path else ALIASES_PATH
    mapping: dict[str, str] = {}
    if not candidate.exists():
        return mapping
    try:
        with candidate.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return mapping

    aliases = raw.get("aliases", {})
    if not isinstance(aliases, dict):
        return mapping
    for canonical, values in aliases.items():
        canonical_key = normalize_team(str(canonical))
        if not canonical_key:
            continue
        mapping[canonical_key] = canonical_key
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            continue
        for value in values:
            key = normalize_team(str(value))
            if key:
                mapping[key] = canonical_key
    return mapping


def canonical_team(name: str, *, alias_path: str | None = None) -> str:
    """Takim adini alias tablosuna gore kanonik normalize forma cevirir."""
    key = normalize_team(name)
    if not key:
        return ""
    return _alias_map(alias_path).get(key, key)


def team_similarity(first: str, second: str) -> float:
    """0-100 arasi benzerlik. Once alias/kanonik, sonra fuzzy."""
    left = canonical_team(first)
    right = canonical_team(second)
    if not left or not right:
        return 0.0
    if left == right:
        return 100.0
    if _rapid_fuzz is not None:
        return float(_rapid_fuzz.ratio(left, right))
    return 100.0 * SequenceMatcher(None, left, right).ratio()


def teams_match(
    first: str,
    second: str,
    *,
    threshold: float = 92.0,
) -> tuple[bool, float]:
    score = team_similarity(first, second)
    return score >= float(threshold), score


def clear_alias_cache() -> None:
    """Testler veya config degisikligi sonrasi alias cache'ini temizler."""
    _alias_map.cache_clear()
