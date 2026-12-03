from __future__ import annotations

from kupon.config import BankrollConfig
from kupon.strategy.bankroll import compute_stake, decide_stake


def test_stake_is_five_percent_of_current_bankroll():
    assert compute_stake(2000.0, 0.05, 1.0) == 100.0
    assert compute_stake(1500.0, 0.05, 1.0) == 75.0


def test_stake_rounds_to_two_decimals():
    assert compute_stake(1234.56, 0.05, 1.0) == 61.73


def test_stake_none_when_below_minimum():
    assert compute_stake(10.0, 0.05, 1.0) is None


def test_stake_none_when_bankrupt():
    assert compute_stake(0.0, 0.05, 1.0) is None


def test_decide_stake_returns_low_bankroll_warning():
    decision = decide_stake(150.0, BankrollConfig(low_bankroll_warn=200.0))
    assert decision.stake == 7.5
    assert decision.warning is not None
    assert decision.message == ""


def test_decide_stake_blocks_when_minimum_not_met():
    decision = decide_stake(10.0, BankrollConfig())
    assert decision.stake is None
    assert "minimum" in decision.message
