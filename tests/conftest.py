from __future__ import annotations

from dataclasses import replace

import pytest

from kupon.config import load_config
from kupon.db import connect, init_db


@pytest.fixture
def config(tmp_path):
    base = load_config()
    # Test icin min_value dusur (test verisi value uretmeyebilir)
    # Base config ve mod-ozel config (dengeli) icin override
    # Tahmini oranlari kapat ki test deterministik olsun
    # max_model_market_diff artir ki test verisi gecsin
    base = replace(
        base,
        filters=replace(
            base.filters,
            min_value=0.8,
            dengeli=replace(base.filters.dengeli, min_value=0.8),
            max_model_market_diff=0.25,
        ),
        odds=replace(base.odds, estimated_enabled=False),
    )
    return replace(
        base,
        app=replace(
            base.app,
            db_path=tmp_path / "test.db",
            cache_dir=tmp_path / "cache",
            log_dir=tmp_path / "logs",
            reports_dir=tmp_path / "reports",
        ),
    )


@pytest.fixture
def conn(config):
    connection = connect(config.app.db_path)
    init_db(connection, config.bankroll.initial)
    yield connection
    connection.close()
