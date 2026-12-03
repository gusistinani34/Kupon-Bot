"""Piyasa kalibrasyon sonuclarinin diskte saklanmasi.

Backtest her piyasa icin ECE (Expected Calibration Error) uretir. Kalibrasyonu
zayif piyasalar otomatik kupona alinmaz. Bu modul, backtest ile kupon uretimi
arasinda kucuk bir JSON kopru kurar; ek servis veya API kullanmaz.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Mapping

CALIBRATION_FILE = "calibration.json"


def calibration_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / CALIBRATION_FILE


def save_calibration(
    cache_dir: Path,
    entries: Mapping[str, Mapping[str, float]],
    logger: logging.Logger | None = None,
) -> Path:
    """Piyasa basina `{"n": ..., "ece": ...}` sozlugunu diske yazar."""
    log = logger or logging.getLogger("kuponbot.calibration")
    path = calibration_path(cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        market: {"n": int(item.get("n", 0)), "ece": float(item.get("ece", 0.0))}
        for market, item in entries.items()
    }
    temp_path = path.with_suffix(path.suffix + ".tmp")
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_path.replace(path)
    except OSError as exc:  # pragma: no cover - disk hatasi
        log.warning("Kalibrasyon dosyasi yazilamadi: %s", exc)
        temp_path.unlink(missing_ok=True)
    return path


def load_calibration(
    cache_dir: Path,
    logger: logging.Logger | None = None,
) -> dict[str, dict[str, float]]:
    log = logger or logging.getLogger("kuponbot.calibration")
    path = calibration_path(cache_dir)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Kalibrasyon dosyasi okunamadi: %s", exc)
        return {}
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, float]] = {}
    for market, item in raw.items():
        if not isinstance(item, dict):
            continue
        try:
            result[str(market)] = {
                "n": float(item.get("n", 0)),
                "ece": float(item.get("ece", 0.0)),
            }
        except (TypeError, ValueError):
            continue
    return result


def blocked_markets(
    cache_dir: Path,
    min_ece: float,
    min_samples: int = 20,
    logger: logging.Logger | None = None,
) -> set[str]:
    """ECE esigini asan ve yeterli orneklemi olan piyasalari dondurur."""
    calibration = load_calibration(cache_dir, logger)
    blocked: set[str] = set()
    for market, item in calibration.items():
        if item.get("n", 0) >= min_samples and item.get("ece", 0.0) > float(min_ece):
            blocked.add(market)
    return blocked
