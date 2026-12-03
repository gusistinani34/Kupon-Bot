"""Model durumunun kalici saklanmasi.

Her calismada tum gecmis sezonlari yeniden islemek yerine, daha once
gorulen maclar atlanir ve lig modelleri diskten yuklenir. Boylece ikinci
ve sonraki calismalar belirgin sekilde hizlanir.

Config hash: model parametreleri degisse state gecersiz kilir.
"""

from __future__ import annotations

import hashlib
import logging
import pickle
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .config import ModelConfig
from .engine.ratings import LeagueModel
from .utils import normalize_team

STATE_VERSION = 1


def _config_hash(config: ModelConfig) -> str:
    """ModelConfig alanlarinin deterministik kisa hash'i."""
    fields = [
        config.elo_k,
        config.elo_home_advantage,
        config.elo_goal_weight,
        config.season_regression,
        config.form_half_life_days,
        config.league_avg_half_life_days,
        config.max_form_matches,
        config.min_team_matches,
        config.shrinkage_k,
        config.rho,
        config.max_goals,
        config.rest_factor_base,
        config.rest_factor_per_day,
        config.rest_factor_max,
        config.lambda_min,
        config.lambda_max,
        config.elo_mult_min,
        config.elo_mult_max,
        config.half_shrinkage_k,
        config.calibration_min_ece,
    ]
    payload = "|".join(repr(f) for f in fields)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass
class ModelState:
    version: int = STATE_VERSION
    config_hash: str = ""
    seen: set[tuple[str, date, str, str]] = field(default_factory=set)
    models: dict[str, LeagueModel] = field(default_factory=dict)


def match_key(league: str, match_date: date, home: str, away: str) -> tuple[str, date, str, str]:
    return (league, match_date, normalize_team(home), normalize_team(away))


def state_path(cache_dir: Path) -> Path:
    return cache_dir / "model_state.pkl"


def load_state(
    path: Path,
    logger: logging.Logger | None = None,
    config_hash: str | None = None,
) -> ModelState | None:
    log = logger or logging.getLogger("kuponbot.model_store")
    if not path.exists():
        return None
    try:
        with path.open("rb") as handle:
            payload = pickle.load(handle)
    except Exception as exc:
        log.warning("Model durumu okunamadi, sifirdan kurulacak: %s", exc)
        return None
    if not isinstance(payload, ModelState) or payload.version != STATE_VERSION:
        log.info("Model durumu surumu uyusmuyor, sifirdan kurulacak")
        return None
    if config_hash is not None and payload.config_hash != config_hash:
        log.info("Model parametreleri degisti, eski model durumu gecersiz kiliniyor")
        return None
    return payload


def save_state(
    path: Path,
    models: dict[str, LeagueModel],
    seen: set[tuple[str, date, str, str]],
    logger: logging.Logger | None = None,
    config_hash: str | None = None,
) -> None:
    log = logger or logging.getLogger("kuponbot.model_store")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    try:
        with temp_path.open("wb") as handle:
            pickle.dump(
                ModelState(
                    version=STATE_VERSION,
                    config_hash=config_hash or "",
                    seen=seen,
                    models=models,
                ),
                handle,
                protocol=pickle.HIGHEST_PROTOCOL,
            )
        temp_path.replace(path)
    except Exception as exc:
        log.warning("Model durumu yazilamadi: %s", exc)
        temp_path.unlink(missing_ok=True)
