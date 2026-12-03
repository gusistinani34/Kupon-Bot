"""config.toml dosyasini tip guvenli dataclass'lara yukler."""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# PyInstaller ile uretilen .exe icinde veriler exe'nin yaninda tutulur.
# Kaynak koddan calisirken proje kok dizini kullanilir.
if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
    BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))
else:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    BUNDLE_ROOT = PROJECT_ROOT


@dataclass(frozen=True)
class AppConfig:
    timezone: str = "Europe/Istanbul"
    db_path: Path = Path("data/kupon.db")
    cache_dir: Path = Path("data/cache")
    log_dir: Path = Path("logs")
    reports_dir: Path = Path("reports")
    log_level: str = "INFO"


@dataclass(frozen=True)
class BankrollConfig:
    initial: float = 2000.0
    stake_pct: float = 0.05
    min_stake: float = 1.0
    low_bankroll_warn: float = 200.0


@dataclass(frozen=True)
class ModeFilterConfig:
    """Mod-ozel filtre parametreleri (base FilterConfig uzerine yazar)."""
    min_final_prob: float | None = None
    min_value: float | None = None
    model_weight: float | None = None
    max_leg_odds: float | None = None
    max_total_odds: float | None = None
    hard_max_total_odds: float | None = None
    min_legs: int | None = None
    max_legs: int | None = None
    tier2_enabled: bool | None = None


@dataclass(frozen=True)
class FilterConfig:
    min_odds: float = 1.15
    min_value: float = 1.03
    max_leg_odds: float = 3.00
    # Hedef toplam oran; asil sert guvenlik siniri hard_max_total_odds.
    max_total_odds: float = 6.00
    hard_max_total_odds: float = 8.00
    min_legs: int = 1
    max_legs: int = 3
    max_legs_per_league: int = 1
    model_weight: float = 0.40
    min_final_prob: float = 0.42
    tier1_leagues: tuple[str, ...] = (
        "E0",
        "SP1",
        "I1",
        "D1",
        "F1",
        "T1",
        "N1",
        "P1",
        "B1",
    )
    tier2_leagues: tuple[str, ...] = ("E1", "I2", "F2", "D2", "SP2", "G1")
    tier2_enabled: bool = False
    guzel_maclar: bool = False
    big_teams: tuple[str, ...] = (
        "Manchester City",
        "Manchester United",
        "Liverpool",
        "Arsenal",
        "Chelsea",
        "Tottenham",
        "Aston Villa",
        "Newcastle",
        "Fenerbahce",
        "Galatasaray",
        "Besiktas",
        "Trabzonspor",
        "Real Madrid",
        "Barcelona",
        "Atletico Madrid",
        "Bayern Munich",
        "Borussia Dortmund",
        "Bayer Leverkusen",
        "Inter",
        "Milan",
        "Juventus",
        "Napoli",
        "Roma",
        "Paris Saint-Germain",
    )
    # Mod-ozel ayarlar (base uzerine yazar)
    garanti: ModeFilterConfig = field(default_factory=ModeFilterConfig)
    dengeli: ModeFilterConfig = field(default_factory=ModeFilterConfig)
    agresif: ModeFilterConfig = field(default_factory=ModeFilterConfig)
    nominal: ModeFilterConfig = field(default_factory=ModeFilterConfig)
    # FAZ B: Coklu kupon ve pick ayarlari
    generate_days: int = 1
    allow_match_reuse_across_coupons: bool = True
    daily_max_risk_pct: float = 0.20
    # Gol Kuponu modu
    gol_kuponu_min_final_prob: float = 0.45
    gol_kuponu_min_value: float = 1.03
    gol_kuponu_max_leg_odds: float = 2.50
    gol_kuponu_model_weight: float = 0.55
    gol_kuponu_max_legs: int = 3
    gol_kuponu_markets: tuple[str, ...] = (
        "O15", "O25", "O35", "U15", "U25", "U35",
        "KG", "KG_YOK", "O25_KG", "U25_KG",
        "DC1X_O25", "DCX2_U25"
    )
    # Tekli Pick ayarlari
    pick_enabled: bool = True
    pick_stake_unit: float = 1.0
    pick_max_per_day: int = 15
    pick_min_final_prob: float = 0.55
    pick_min_value: float = 1.05

    # FAZ C: Guzel Maclar modu icin ayarlar
    derbies: tuple[str, ...] = (
        "fenerbahce-galatasaray",
        "besiktas-fenerbahce",
        "galatasaray-besiktas",
        "trabzonspor-fenerbahce",
        "manchester united-liverpool",
        "manchester city-manchester united",
        "arsenal-tottenham",
        "chelsea-arsenal",
        "liverpool-everton",
        "real madrid-barcelona",
        "real madrid-atletico madrid",
        "bayern munich-borussia dortmund",
        "inter-milan",
        "juventus-torino",
        "napoli-roma",
        "psg-marseille",
        "psg-lyon",
        "ajax-feyenoord",
        "psv-ajax",
        "benfica-porto",
        "sporting-benfica",
    )
    elo_top_percentile: float = 0.75
    guzel_maclar_min_value: float = 0.97
    guzel_maclar_odds_min: float = 1.50
    guzel_maclar_odds_max: float = 2.30
    max_model_market_diff: float = 0.10
    confidence_weight_p_final: float = 0.50
    confidence_weight_model_market_agreement: float = 0.30
    confidence_weight_odds_range: float = 0.20
    guzel_maclar_min_guzel_mac: int = 1


@dataclass(frozen=True)
class ModelConfig:
    elo_k: float = 20.0
    elo_home_advantage: float = 60.0
    elo_goal_weight: float = 0.0010
    season_regression: float = 0.25
    form_half_life_days: float = 120.0
    league_avg_half_life_days: float = 365.0
    max_form_matches: int = 10
    min_team_matches: int = 3
    shrinkage_k: float = 4.0
    rho: float = -0.08
    max_goals: int = 10
    rest_factor_base: float = 0.90
    rest_factor_per_day: float = 0.015
    rest_factor_max: float = 1.02
    lambda_min: float = 0.20
    lambda_max: float = 4.00
    elo_mult_min: float = 0.70
    elo_mult_max: float = 1.40
    half_shrinkage_k: float = 20.0
    calibration_min_ece: float = 0.08


@dataclass(frozen=True)
class DataConfig:
    leagues: tuple[str, ...] = (
        "E0",
        "E1",
        "D1",
        "D2",
        "I1",
        "I2",
        "SP1",
        "SP2",
        "F1",
        "F2",
        "N1",
        "B1",
        "P1",
        "T1",
        "G1",
    )
    history_seasons: int = 4
    request_delay_seconds: float = 0.5
    fixtures_ttl_hours: float = 0.5
    season_ttl_hours: float = 1.0
    timeout_seconds: int = 10
    max_workers: int = 5
    retries: int = 1
    static_season_no_refresh: bool = True


@dataclass(frozen=True)
class SettlementConfig:
    void_after_days: int = 3
    # Mac eslestirmede tarih penceresi (gun). Gece yarisi/saat dilimi icin 1.
    match_window_days: int = 1
    fuzzy_threshold: float = 92.0
    fuzzy_ambiguous_threshold: float = 80.0
    auto_settle_interval_minutes: int = 15
    auto_settle_on_start: bool = True


@dataclass(frozen=True)
class LiveConfig:
    # Eski surumle uyumlu genis pencere (API/CLI geriye donuk uyumluluk).
    window_minutes: int = 150
    # Kullanici arayuzunde "canli" kupon icin siki pencere.
    strict_window_minutes: int = 15


@dataclass(frozen=True)
class OddsConfig:
    estimated_enabled: bool = True
    allow_estimated_in_coupon: bool = False
    margin_single: float = 0.06
    margin_combo: float = 0.10
    max_estimated_odds: float = 8.0


@dataclass(frozen=True)
class OddsApiConfig:
    """Anahtarli, ucretsiz katmanli opsiyonel servis. Varsayilan KAPALI."""

    enabled: bool = False
    api_key: str = ""
    base_url: str = "https://api.the-odds-api.com/v4"
    daily_limit: int = 100


@dataclass(frozen=True)
class ScheduleConfig:
    generate_time: str = "09:00"
    settle_time: str = "23:30"


@dataclass(frozen=True)
class Config:
    app: AppConfig = field(default_factory=AppConfig)
    bankroll: BankrollConfig = field(default_factory=BankrollConfig)
    filters: FilterConfig = field(default_factory=FilterConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    data: DataConfig = field(default_factory=DataConfig)
    settlement: SettlementConfig = field(default_factory=SettlementConfig)
    live: LiveConfig = field(default_factory=LiveConfig)
    odds: OddsConfig = field(default_factory=OddsConfig)
    odds_api: OddsApiConfig = field(default_factory=OddsApiConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    source_path: Path | None = None


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _section(raw: dict, name: str) -> dict:
    value = raw.get(name, {})
    return value if isinstance(value, dict) else {}


def _float(section: dict, key: str, default: float) -> float:
    try:
        return float(section.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _int(section: dict, key: str, default: int) -> int:
    try:
        return int(section.get(key, default))
    except (TypeError, ValueError):
        return int(default)


def _str(section: dict, key: str, default: str) -> str:
    value = section.get(key, default)
    return str(value) if value is not None else default


def _bool(section: dict, key: str, default: bool) -> bool:
    value = section.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "evet", "on"}
    return bool(value)


def _str_list(section: dict, key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    value = section.get(key, default)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return default
    result = tuple(str(item).strip() for item in value if str(item).strip())
    return result or default


def _time_string(value: str) -> str:
    datetime.strptime(value, "%H:%M")
    return value


def load_config(path: str | Path | None = None) -> Config:
    """Config dosyasini yukler; dosya yoksa guvenli varsayilanlari kullanir."""
    env_path = os.environ.get("KUPON_CONFIG")
    explicit = path or env_path
    candidate = Path(explicit) if explicit else PROJECT_ROOT / "config.toml"

    # Tek dosyalik .exe icinde config.toml paketin icinde gelir; disarida
    # kullanici tarafindan duzenlenmis bir kopya yoksa paketlenmis dosya okunur.
    if not candidate.exists() and not explicit:
        bundled = BUNDLE_ROOT / "config.toml"
        if bundled.exists() and bundled != candidate:
            candidate = bundled

    raw: dict = {}
    source: Path | None = None
    if candidate.exists():
        with candidate.open("rb") as handle:
            raw = tomllib.load(handle)
        source = candidate.resolve()

    app = _section(raw, "app")
    bankroll = _section(raw, "bankroll")
    filters = _section(raw, "filters")
    model = _section(raw, "model")
    data = _section(raw, "data")
    settlement = _section(raw, "settlement")
    live = _section(raw, "live")
    odds = _section(raw, "odds")
    odds_api = _section(raw, "odds_api")
    schedule = _section(raw, "schedule")

    leagues_raw = data.get("leagues", DataConfig.leagues)
    if isinstance(leagues_raw, str):
        leagues_raw = [leagues_raw]
    leagues = tuple(str(code).strip().upper() for code in leagues_raw if str(code).strip())

    # Parse mode-specific filters (before Config() call)
    def _mode_filter(raw: dict, prefix: str) -> ModeFilterConfig:
        sec = raw.get(prefix, {})
        if not isinstance(sec, dict):
            sec = {}
        return ModeFilterConfig(
            min_final_prob=_float(sec, "min_final_prob", None) if "min_final_prob" in sec else None,
            min_value=_float(sec, "min_value", None) if "min_value" in sec else None,
            model_weight=_float(sec, "model_weight", None) if "model_weight" in sec else None,
            max_leg_odds=_float(sec, "max_leg_odds", None) if "max_leg_odds" in sec else None,
            max_total_odds=_float(sec, "max_total_odds", None) if "max_total_odds" in sec else None,
            hard_max_total_odds=_float(sec, "hard_max_total_odds", None) if "hard_max_total_odds" in sec else None,
            min_legs=_int(sec, "min_legs", None) if "min_legs" in sec else None,
            max_legs=_int(sec, "max_legs", None) if "max_legs" in sec else None,
            tier2_enabled=_bool(sec, "tier2_enabled", None) if "tier2_enabled" in sec else None,
        )

    garanti_cfg = _mode_filter(filters, "garanti")
    dengeli_cfg = _mode_filter(filters, "dengeli")
    agresif_cfg = _mode_filter(filters, "agresif")
    nominal_cfg = _mode_filter(filters, "nominal")

    config = Config(
        app=AppConfig(
            timezone=_str(app, "timezone", "Europe/Istanbul"),
            db_path=_path(_str(app, "db_path", "data/kupon.db")),
            cache_dir=_path(_str(app, "cache_dir", "data/cache")),
            log_dir=_path(_str(app, "log_dir", "logs")),
            reports_dir=_path(_str(app, "reports_dir", "reports")),
            log_level=_str(app, "log_level", "INFO").upper(),
        ),
        bankroll=BankrollConfig(
            initial=_float(bankroll, "initial", 2000.0),
            stake_pct=_float(bankroll, "stake_pct", 0.05),
            min_stake=_float(bankroll, "min_stake", 1.0),
            low_bankroll_warn=_float(bankroll, "low_bankroll_warn", 200.0),
        ),
        filters=FilterConfig(
                min_odds=_float(filters, "min_odds", 1.15),
                min_value=_float(filters, "min_value", 1.03),
                max_leg_odds=_float(filters, "max_leg_odds", 3.00),
                max_total_odds=_float(filters, "max_total_odds", 6.00),
                hard_max_total_odds=_float(filters, "hard_max_total_odds", 8.00),
                min_legs=_int(filters, "min_legs", 1),
                max_legs=_int(filters, "max_legs", 3),
                max_legs_per_league=_int(filters, "max_legs_per_league", 1),
                model_weight=_float(filters, "model_weight", 0.40),
                min_final_prob=_float(filters, "min_final_prob", 0.42),
                tier1_leagues=_str_list(
                    filters, "tier1_leagues", FilterConfig.tier1_leagues
                ),
                tier2_leagues=_str_list(
                    filters, "tier2_leagues", FilterConfig.tier2_leagues
                ),
                tier2_enabled=_bool(filters, "tier2_enabled", False),
                guzel_maclar=_bool(filters, "guzel_maclar", False),
                big_teams=_str_list(filters, "big_teams", FilterConfig.big_teams),
                # Mod-ozel ayarlar (base uzerine yazar)
                garanti=garanti_cfg,
                dengeli=dengeli_cfg,
                agresif=agresif_cfg,
                nominal=nominal_cfg,
                # FAZ B
                generate_days=_int(filters, "generate_days", 1),
                allow_match_reuse_across_coupons=_bool(
                    filters, "allow_match_reuse_across_coupons", True
                ),
                daily_max_risk_pct=_float(filters, "daily_max_risk_pct", 0.20),
                gol_kuponu_min_final_prob=_float(
                    filters, "gol_kuponu_min_final_prob", 0.45
                ),
                gol_kuponu_min_value=_float(filters, "gol_kuponu_min_value", 1.03),
                gol_kuponu_max_leg_odds=_float(filters, "gol_kuponu_max_leg_odds", 2.50),
                gol_kuponu_model_weight=_float(filters, "gol_kuponu_model_weight", 0.55),
                gol_kuponu_max_legs=_int(filters, "gol_kuponu_max_legs", 3),
                gol_kuponu_markets=_str_list(
                    filters, "gol_kuponu_markets", FilterConfig.gol_kuponu_markets
                ),
                pick_enabled=_bool(filters, "pick_enabled", True),
                pick_stake_unit=_float(filters, "pick_stake_unit", 1.0),
                pick_max_per_day=_int(filters, "pick_max_per_day", 15),
                pick_min_final_prob=_float(filters, "pick_min_final_prob", 0.55),
                pick_min_value=_float(filters, "pick_min_value", 1.05),
                # FAZ C
                derbies=_str_list(filters, "derbies", FilterConfig.derbies),
                elo_top_percentile=_float(filters, "elo_top_percentile", 0.75),
                guzel_maclar_min_value=_float(filters, "guzel_maclar_min_value", 0.97),
                guzel_maclar_odds_min=_float(filters, "guzel_maclar_odds_min", 1.50),
                guzel_maclar_odds_max=_float(filters, "guzel_maclar_odds_max", 2.30),
                max_model_market_diff=_float(filters, "max_model_market_diff", 0.10),
                confidence_weight_p_final=_float(filters, "confidence_weight_p_final", 0.50),
                confidence_weight_model_market_agreement=_float(
                    filters, "confidence_weight_model_market_agreement", 0.30
                ),
                confidence_weight_odds_range=_float(filters, "confidence_weight_odds_range", 0.20),
                guzel_maclar_min_guzel_mac=_int(filters, "guzel_maclar_min_guzel_mac", 1),
            ),
        model=ModelConfig(
            elo_k=_float(model, "elo_k", 20.0),
            elo_home_advantage=_float(model, "elo_home_advantage", 60.0),
            elo_goal_weight=_float(model, "elo_goal_weight", 0.0010),
            season_regression=_float(model, "season_regression", 0.25),
            form_half_life_days=_float(model, "form_half_life_days", 120.0),
            league_avg_half_life_days=_float(model, "league_avg_half_life_days", 365.0),
            max_form_matches=_int(model, "max_form_matches", 10),
            min_team_matches=_int(model, "min_team_matches", 3),
            shrinkage_k=_float(model, "shrinkage_k", 4.0),
            rho=_float(model, "rho", -0.08),
            max_goals=_int(model, "max_goals", 10),
            rest_factor_base=_float(model, "rest_factor_base", 0.90),
            rest_factor_per_day=_float(model, "rest_factor_per_day", 0.015),
            rest_factor_max=_float(model, "rest_factor_max", 1.02),
            lambda_min=_float(model, "lambda_min", 0.20),
            lambda_max=_float(model, "lambda_max", 4.00),
            elo_mult_min=_float(model, "elo_mult_min", 0.70),
            elo_mult_max=_float(model, "elo_mult_max", 1.40),
            half_shrinkage_k=_float(model, "half_shrinkage_k", 20.0),
            calibration_min_ece=_float(model, "calibration_min_ece", 0.08),
        ),
        data=DataConfig(
            leagues=leagues or DataConfig.leagues,
            history_seasons=_int(data, "history_seasons", 4),
            request_delay_seconds=_float(data, "request_delay_seconds", 0.5),
            fixtures_ttl_hours=_float(data, "fixtures_ttl_hours", 0.5),
            season_ttl_hours=_float(data, "season_ttl_hours", 1.0),
            timeout_seconds=_int(data, "timeout_seconds", 10),
            max_workers=_int(data, "max_workers", 5),
            retries=_int(data, "retries", 1),
            static_season_no_refresh=_bool(data, "static_season_no_refresh", True),
        ),
        settlement=SettlementConfig(
            void_after_days=_int(settlement, "void_after_days", 3),
            match_window_days=_int(settlement, "match_window_days", 1),
            fuzzy_threshold=_float(settlement, "fuzzy_threshold", 92.0),
            fuzzy_ambiguous_threshold=_float(
                settlement, "fuzzy_ambiguous_threshold", 80.0
            ),
            auto_settle_interval_minutes=_int(
                settlement, "auto_settle_interval_minutes", 15
            ),
            auto_settle_on_start=_bool(settlement, "auto_settle_on_start", True),
        ),
        live=LiveConfig(
            window_minutes=_int(live, "window_minutes", 150),
            strict_window_minutes=_int(live, "strict_window_minutes", 15),
        ),
        odds=OddsConfig(
            estimated_enabled=_bool(odds, "estimated_enabled", True),
            allow_estimated_in_coupon=_bool(
                odds, "allow_estimated_in_coupon", False
            ),
            margin_single=_float(odds, "margin_single", 0.06),
            margin_combo=_float(odds, "margin_combo", 0.10),
            max_estimated_odds=_float(odds, "max_estimated_odds", 8.0),
        ),
        odds_api=OddsApiConfig(
            enabled=_bool(odds_api, "enabled", False),
            api_key=_str(odds_api, "api_key", ""),
            base_url=_str(odds_api, "base_url", "https://api.the-odds-api.com/v4"),
            daily_limit=_int(odds_api, "daily_limit", 100),
        ),
        schedule=ScheduleConfig(
            generate_time=_time_string(_str(schedule, "generate_time", "09:00")),
            settle_time=_time_string(_str(schedule, "settle_time", "23:30")),
        ),
        source_path=source,
    )

    _validate(config)
    return config


def _validate(config: Config) -> None:
    """Hatali ayarlarin sessizce yanlis sonuc uretmesini engeller."""
    try:
        ZoneInfo(config.app.timezone)
    except Exception as exc:  # pragma: no cover - platforma bagli
        raise ValueError(f"Gecersiz saat dilimi: {config.app.timezone}") from exc

    if config.bankroll.initial <= 0:
        raise ValueError("bankroll.initial sifirdan buyuk olmali")
    if not 0 < config.bankroll.stake_pct <= 1:
        raise ValueError("bankroll.stake_pct 0 ile 1 arasinda olmali")
    if config.bankroll.min_stake < 0:
        raise ValueError("bankroll.min_stake negatif olamaz")

    if config.filters.min_odds < 1.0:
        raise ValueError("filters.min_odds en az 1.0 olmali")
    if config.filters.min_value < 1.0:
        raise ValueError("filters.min_value en az 1.0 olmali")
    if config.filters.max_leg_odds <= config.filters.min_odds:
        raise ValueError("filters.max_leg_odds, min_odds'tan buyuk olmali")
    if config.filters.max_total_odds <= config.filters.max_leg_odds:
        raise ValueError("filters.max_total_odds, max_leg_odds'tan buyuk olmali")
    if config.filters.hard_max_total_odds < config.filters.max_total_odds:
        raise ValueError("hard_max_total_odds, max_total_odds'tan kucuk olamaz")
    if not 1 <= config.filters.min_legs <= config.filters.max_legs <= 3:
        raise ValueError("Kupon 1-3 maclik olmali (min_legs/max_legs)")
    if config.filters.max_legs_per_league < 1:
        raise ValueError("filters.max_legs_per_league en az 1 olmali")
    if not 0.0 <= config.filters.model_weight <= 1.0:
        raise ValueError("filters.model_weight 0 ile 1 arasinda olmali")
    if not 0.0 < config.filters.min_final_prob <= 1.0:
        raise ValueError("filters.min_final_prob 0 ile 1 arasinda olmali")

    if config.model.max_goals < 5 or config.model.max_goals > 20:
        raise ValueError("model.max_goals 5-20 arasinda olmali")
    if not -0.5 <= config.model.rho <= 0.5:
        raise ValueError("model.rho -0.5 ile 0.5 arasinda olmali")
    if config.model.min_team_matches < 0:
        raise ValueError("model.min_team_matches negatif olamaz")
    if config.model.form_half_life_days <= 0 or config.model.league_avg_half_life_days <= 0:
        raise ValueError("Yari omur degerleri sifirdan buyuk olmali")
    if config.model.lambda_min <= 0 or config.model.lambda_min >= config.model.lambda_max:
        raise ValueError("lambda_min < lambda_max ve ikisi de pozitif olmali")
    if config.model.elo_mult_min <= 0 or config.model.elo_mult_min >= config.model.elo_mult_max:
        raise ValueError("elo_mult_min < elo_mult_max ve ikisi de pozitif olmali")

    if config.data.history_seasons < 1:
        raise ValueError("data.history_seasons en az 1 olmali")
    if not config.data.leagues:
        raise ValueError("data.leagues bos olamaz")
    if config.data.request_delay_seconds < 0:
        raise ValueError("request_delay_seconds negatif olamaz")
    if config.data.fixtures_ttl_hours <= 0 or config.data.season_ttl_hours <= 0:
        raise ValueError("Cache TTL degerleri pozitif olmali")
    if config.data.timeout_seconds <= 0:
        raise ValueError("data.timeout_seconds pozitif olmali")
    if config.data.max_workers < 1:
        raise ValueError("data.max_workers en az 1 olmali")
    if config.data.retries < 0:
        raise ValueError("data.retries negatif olamaz")

    if config.settlement.void_after_days < 0:
        raise ValueError("settlement.void_after_days negatif olamaz")
    if config.settlement.match_window_days < 0:
        raise ValueError("settlement.match_window_days negatif olamaz")
    if not 0 < config.settlement.fuzzy_ambiguous_threshold <= config.settlement.fuzzy_threshold <= 100:
        raise ValueError("Fuzzy esikleri 0-100 arasinda ve ambiguous <= threshold olmali")
    if config.settlement.auto_settle_interval_minutes < 1:
        raise ValueError("auto_settle_interval_minutes en az 1 olmali")
    if not 15 <= config.live.window_minutes <= 360:
        raise ValueError("live.window_minutes 15-360 arasinda olmali")
    if not 1 <= config.live.strict_window_minutes <= 360:
        raise ValueError("live.strict_window_minutes 1-360 arasinda olmali")

    if not 0.0 <= config.odds.margin_single < 1.0:
        raise ValueError("odds.margin_single 0-1 arasinda olmali")
    if not 0.0 <= config.odds.margin_combo < 1.0:
        raise ValueError("odds.margin_combo 0-1 arasinda olmali")
    if config.odds.max_estimated_odds <= 1.0:
        raise ValueError("odds.max_estimated_odds 1'den buyuk olmali")
    if config.odds_api.daily_limit < 0:
        raise ValueError("odds_api.daily_limit negatif olamaz")
