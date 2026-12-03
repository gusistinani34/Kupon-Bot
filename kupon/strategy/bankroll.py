"""Kasa yonetimi: guncel kasanin sabit yuzdesi."""

from __future__ import annotations

from dataclasses import dataclass

from ..config import BankrollConfig
from ..utils import round_money


@dataclass(frozen=True)
class StakeDecision:
    stake: float | None
    message: str = ""
    warning: str | None = None


def compute_stake(balance: float, stake_pct: float, min_stake: float) -> float | None:
    """Kasadan yatirilacak tutari hesaplar; uygun degilse None."""
    balance = round_money(balance)
    if balance <= 0:
        return None
    stake = round_money(balance * float(stake_pct))
    if stake < float(min_stake):
        return None
    return min(stake, balance)


def decide_stake(balance: float, config: BankrollConfig) -> StakeDecision:
    """Bahis kararini ve olasi kasa uyarisini birlikte dondurur."""
    balance = round_money(balance)
    warning = None
    if balance <= config.low_bankroll_warn:
        warning = (
            f"Kasa dusuk: {balance:.2f} TL "
            f"(uyari esigi {config.low_bankroll_warn:.2f} TL)."
        )

    stake = compute_stake(balance, config.stake_pct, config.min_stake)
    if stake is None:
        if balance <= 0:
            message = "Kasa bitti; yeni kupon uretilmedi."
        else:
            raw = round_money(balance * config.stake_pct)
            message = (
                f"Hesaplanan bahis {raw:.2f} TL, minimum {config.min_stake:.2f} TL altinda; "
                "kupon uretilmedi."
            )
        return StakeDecision(None, message, warning)

    return StakeDecision(stake, "", warning)
