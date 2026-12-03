"""Komut satiri arayuzu.

Ornekler:
    python main.py init
    python main.py update-data
    python main.py generate
    python main.py generate-live
    python main.py generate --date 2026-11-08 --dry-run
    python main.py settle
    python main.py backtest
    python main.py stats
    python main.py daemon
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from kupon.backtest import format_report, run_backtest
from kupon.config import Config, load_config
from kupon.data.cache import DataError
from kupon.data.football_data_uk import FootballDataUkProvider
from kupon.db import connect, get_current_bankroll, init_db
from kupon.generate import generate_daily_coupon, generate_live_coupon, explain_no_coupon, generate_all_daily_coupons, generate_daily_picks
from kupon.logging_setup import setup_logging
from kupon.markets import MARKET_LABELS
from kupon.settlement import settle_pending
from kupon.stats import dashboard_stats
from kupon.utils import parse_date, recent_season_codes, today_local


def _prepare(config: Config):
    logger = setup_logging(config.app.log_dir, config.app.log_level)
    conn = connect(config.app.db_path)
    init_db(conn, config.bankroll.initial)
    provider = FootballDataUkProvider(config, logger)
    return logger, conn, provider


def _print_candidates(candidates, limit: int = 10) -> None:
    if not candidates:
        return
    print("\nAday secimler (ilk %d):" % min(limit, len(candidates)))
    print(
        f"{'Lig':<24} {'Tarih':<12} {'Mac':<42} {'Piyasa':<24} "
        f"{'Oran':>6} {'p_final%':>8} {'Edge':>7} {'Kaynak':>8}"
    )
    print("-" * 140)
    for candidate in candidates[:limit]:
        match = f"{candidate.home} - {candidate.away}"
        print(
            f"{candidate.league_name[:23]:<24} {candidate.match_date.isoformat():<12} "
            f"{match[:41]:<42} {MARKET_LABELS[candidate.market][:23]:<24} "
            f"{candidate.odds:>6.2f} {candidate.probability * 100:>8.1f} "
            f"{candidate.edge_display:>7} {candidate.odds_source:>8}"
        )


def cmd_init(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, _provider = _prepare(config)
    print(f"Veritabani hazir: {config.app.db_path}")
    print(f"Mevcut kasa: {get_current_bankroll(conn):.2f} TL")
    logger.info("init tamamlandi")
    conn.close()
    return 0


def cmd_update_data(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    print("Veriler indiriliyor (cache varsa tekrar indirilmez)...")
    fixtures = provider.get_fixtures()
    seasons = recent_season_codes(today_local(config.app.timezone), config.data.history_seasons)
    records = provider.get_results(seasons)
    print(f"Yaklasan mac: {len(fixtures)}")
    print(f"Gecmis mac: {len(records)} (sezonlar: {', '.join(seasons)})")
    logger.info("update-data tamamlandi: %d fixture, %d sonuc", len(fixtures), len(records))
    conn.close()
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    target_date = parse_date(args.date) if args.date else today_local(config.app.timezone)
    result = generate_daily_coupon(
        conn,
        config,
        provider,
        logger,
        target_date=target_date,
        dry_run=args.dry_run,
        coupon_mode=args.mode,
        explain=args.explain,
    )
    print(result.message)

    if result.explanation:
        print("\n" + result.explanation)

    if result.selected:
        print("\nKupon secimleri:")
        _print_candidates(result.selected, limit=len(result.selected))
        if result.stake is not None:
            print(
                f"\nBahis: {result.stake:.2f} TL | Kasa (once): "
                f"{result.bankroll_before:.2f} TL"
            )
        if result.warning:
            print(f"UYARI: {result.warning}")
        if args.dry_run:
            print("Dry-run: veritabani degistirilmedi.")
    elif result.candidates and args.dry_run:
        _print_candidates(result.candidates, limit=10)
        print("Dry-run: veritabani degistirilmedi.")

    conn.close()
    return 0


def cmd_generate_live(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    result = generate_live_coupon(
        conn,
        config,
        provider,
        logger,
        dry_run=args.dry_run,
        live_window_minutes=config.live.strict_window_minutes,
        coupon_mode=args.mode,
    )
    print(result.message)

    if result.selected:
        print("\nCanli kupon secimleri:")
        _print_candidates(result.selected, limit=len(result.selected))
        if result.stake is not None:
            print(
                f"\nBahis: {result.stake:.2f} TL | Kasa (once): "
                f"{result.bankroll_before:.2f} TL"
            )
        if result.warning:
            print(f"UYARI: {result.warning}")
        if args.dry_run:
            print("Dry-run: veritabani degistirilmedi.")

    conn.close()
    return 0


def cmd_generate_all(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    target_date = parse_date(args.date) if args.date else today_local(config.app.timezone)
    modes = args.modes.split(",") if args.modes else None
    results = generate_all_daily_coupons(
        conn,
        config,
        provider,
        logger,
        target_date=target_date,
        dry_run=args.dry_run,
        force_refresh=args.force_refresh,
        modes=modes,
    )
    print(f"\n=== {target_date} icin GunUN KUPONLARI ({len(results)} mod) ===")
    for r in results:
        status = f"#{r.coupon_id}" if r.coupon_id else "URETILEMEDI"
        print(f"  [{r.mode:12}] {status} - {r.message}")
        if r.selected and args.verbose:
            _print_candidates(r.selected, limit=len(r.selected))
    conn.close()
    return 0


def cmd_generate_picks(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    target_date = parse_date(args.date) if args.date else today_local(config.app.timezone)
    results = generate_daily_picks(
        conn,
        config,
        provider,
        logger,
        target_date=target_date,
        dry_run=args.dry_run,
        force_refresh=args.force_refresh,
    )
    print(f"\n=== {target_date} icin TEKLI PICK'LER ({len(results)} adet) ===")
    for r in results:
        status = f"#{r.coupon_id}" if r.coupon_id else "URETILEMEDI"
        print(f"  {status} - {r.message}")
    conn.close()
    return 0


def cmd_settle(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    summary = settle_pending(conn, config, provider, logger)
    for message in summary.messages:
        print(message)
    print(
        f"\nKontrol edilen kupon: {summary.coupons_checked} | "
        f"Sonuclanan kupon: {summary.coupons_settled} | "
        f"Secim: {summary.selections_settled} "
        f"(tuttu {summary.won}, yatti {summary.lost}, iptal {summary.void}) | "
        f"Bekleyen secim: {summary.pending}"
    )
    conn.close()
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    report = run_backtest(
        config,
        provider,
        eval_season=args.eval_season,
        history_seasons=args.seasons,
        logger=logger,
        save=not args.no_save,
    )
    print(format_report(report))
    conn.close()
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, _provider = _prepare(config)
    stats = dashboard_stats(conn)
    print("=" * 60)
    print("KASA / PERFORMANS OZETI")
    print("=" * 60)
    print(f"Mevcut kasa          : {stats['current_bankroll']:.2f} TL")
    print(f"Toplam kupon         : {stats['total_coupons']}")
    print(
        f"Kazanan / kaybeden   : {stats['won_coupons']} / {stats['lost_coupons']} "
        f"(iptal {stats['void_coupons']}, beklemede {stats['pending_coupons']})"
    )
    print(f"Kupon isabet         : {stats['coupon_hit_pct']:.1f}%")
    print(f"Tekil secim isabet   : {stats['selection_hit_pct']:.1f}%")
    print(f"Toplam yatirilan     : {stats['total_staked']:.2f} TL")
    print(f"Toplam odeme         : {stats['total_payout']:.2f} TL")
    print(f"Kar                  : {stats['profit']:.2f} TL")
    print(f"ROI (sonuclanmis)    : {stats['roi_pct']:.2f}%")
    print(f"Max drawdown         : {stats['max_drawdown']:.2f} TL (%{stats['max_drawdown_pct']:.1f})")
    print(
        f"En uzun seri         : kazanan {stats['longest_win_streak']}, "
        f"kaybeden {stats['longest_loss_streak']}"
    )
    logger.info("stats calistirildi")
    conn.close()
    return 0


def cmd_explain(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger, conn, provider = _prepare(config)
    target_date = parse_date(args.date) if args.date else today_local(config.app.timezone)
    days = getattr(args, 'days', 1)
    mode = getattr(args, 'mode', 'dengeli')
    result = explain_no_coupon(
        conn,
        config,
        provider,
        logger,
        target_date=target_date,
        days=days,
        mode=mode,
    )
    print(result)
    conn.close()
    return 0


def _scheduler_job_generate(config: Config) -> None:
    logger, conn, provider = _prepare(config)
    try:
        result = generate_daily_coupon(conn, config, provider, logger)
        logger.info("Zamanlanmis generate: %s", result.message)
    except Exception:
        logger.exception("Zamanlanmis generate hatasi")
    finally:
        conn.close()


def _scheduler_job_settle(config: Config) -> None:
    logger, conn, provider = _prepare(config)
    try:
        summary = settle_pending(conn, config, provider, logger, force_refresh=True)
        logger.info(
            "Zamanlanmis settle: %d kupon, %d secim sonuclandi",
            summary.coupons_settled,
            summary.selections_settled,
        )
    except Exception:
        logger.exception("Zamanlanmis settle hatasi")
    finally:
        conn.close()


def cmd_daemon(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    logger = setup_logging(config.app.log_dir, config.app.log_level)
    generate_hour, generate_minute = (int(part) for part in config.schedule.generate_time.split(":"))
    settle_hour, settle_minute = (int(part) for part in config.schedule.settle_time.split(":"))

    scheduler = BlockingScheduler(timezone=config.app.timezone)
    scheduler.add_job(
        _scheduler_job_generate,
        CronTrigger(
            hour=generate_hour,
            minute=generate_minute,
            timezone=config.app.timezone,
        ),
        args=[config],
        id="generate",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _scheduler_job_settle,
        CronTrigger(
            hour=settle_hour,
            minute=settle_minute,
            timezone=config.app.timezone,
        ),
        args=[config],
        id="settle",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _scheduler_job_settle,
        IntervalTrigger(
            minutes=config.settlement.auto_settle_interval_minutes,
            timezone=config.app.timezone,
        ),
        args=[config],
        id="settle-interval",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    logger.info(
        "Zamanlayici basladi: generate %s, settle %s, oto-settle %d dk (%s)",
        config.schedule.generate_time,
        config.schedule.settle_time,
        config.settlement.auto_settle_interval_minutes,
        config.app.timezone,
    )
    if config.settlement.auto_settle_on_start:
        try:
            _scheduler_job_settle(config)
        except Exception:
            logger.exception("Baslangic oto-settle hatasi")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Zamanlayici durduruldu")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--config",
        default=None,
        help="Alternatif config.toml yolu (varsayilan: proje kokundeki config.toml)",
    )

    parser = argparse.ArgumentParser(
        description="Kupon Bot - sanal futbol kupon tahmin ve takip sistemi",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", parents=[parent], help="Veritabanini kur")
    init_parser.set_defaults(func=cmd_init)

    update_parser = subparsers.add_parser(
        "update-data", parents=[parent], help="Ucretsiz CSV verilerini indir/cache'le"
    )
    update_parser.set_defaults(func=cmd_update_data)

    generate_parser = subparsers.add_parser(
        "generate", parents=[parent], help="Gunluk sanal kupon uret"
    )
    generate_parser.add_argument("--date", default=None, help="YYYY-MM-DD (varsayilan: bugun)")
    generate_parser.add_argument(
        "--dry-run", action="store_true", help="Veritabanina yazmadan onizleme"
    )
    generate_parser.add_argument(
        "--mode",
        choices=["guvenli", "dengeli", "value", "guzel_maclar", "gol_kuponu"],
        default="dengeli",
        help="Kupon modu (varsayilan: dengeli)",
    )
    generate_parser.add_argument(
        "--explain",
        action="store_true",
        help="Secilen ve elenen adayların nedenini göster",
    )
    generate_parser.set_defaults(func=cmd_generate)

    live_parser = subparsers.add_parser(
        "generate-live", parents=[parent], help="Su an canli maclara sanal kupon uret"
    )
    live_parser.add_argument(
        "--dry-run", action="store_true", help="Veritabanina yazmadan onizleme"
    )
    live_parser.add_argument(
        "--mode",
        choices=["guvenli", "dengeli", "value"],
        default="dengeli",
        help="Kupon modu (varsayilan: dengeli)",
    )
    live_parser.set_defaults(func=cmd_generate_live)

    generate_all_parser = subparsers.add_parser(
        "generate-all", parents=[parent], help="Gunun tum modlarda kuponlarini uret"
    )
    generate_all_parser.add_argument("--date", default=None, help="YYYY-MM-DD (varsayilan: bugun)")
    generate_all_parser.add_argument(
        "--dry-run", action="store_true", help="Veritabanina yazmadan onizleme"
    )
    generate_all_parser.add_argument(
        "--force-refresh", action="store_true", help="Cache'i gec ve taze veri cek"
    )
    generate_all_parser.add_argument(
        "--modes", default=None, help="Mod listesi (virgulle ayrilmis: guvenli,dengeli,...)"
    )
    generate_all_parser.add_argument(
        "--verbose", action="store_true", help="Secim detaylarini goster"
    )
    generate_all_parser.set_defaults(func=cmd_generate_all)

    generate_picks_parser = subparsers.add_parser(
        "generate-picks", parents=[parent], help="Gunluk tekli pick'leri uret"
    )
    generate_picks_parser.add_argument("--date", default=None, help="YYYY-MM-DD (varsayilan: bugun)")
    generate_picks_parser.add_argument(
        "--dry-run", action="store_true", help="Veritabanina yazmadan onizleme"
    )
    generate_picks_parser.add_argument(
        "--force-refresh", action="store_true", help="Cache'i gec ve taze veri cek"
    )
    generate_picks_parser.set_defaults(func=cmd_generate_picks)

    settle_parser = subparsers.add_parser(
        "settle", parents=[parent], help="Sonuclari cek ve kuponlari sonuclandir"
    )
    settle_parser.set_defaults(func=cmd_settle)

    backtest_parser = subparsers.add_parser(
        "backtest", parents=[parent], help="Walk-forward backtest ve kalibrasyon"
    )
    backtest_parser.add_argument(
        "--eval-season", default=None, help="Degerlendirilecek sezon kodu (ornek: 2526)"
    )
    backtest_parser.add_argument(
        "--seasons", type=int, default=None, help="Indirilecek sezon sayisi"
    )
    backtest_parser.add_argument(
        "--no-save", action="store_true", help="Rapor dosyalarini kaydetme"
    )
    backtest_parser.set_defaults(func=cmd_backtest)

    stats_parser = subparsers.add_parser("stats", parents=[parent], help="Ozet istatistikler")
    stats_parser.set_defaults(func=cmd_stats)

    explain_parser = subparsers.add_parser(
        "explain", parents=[parent], help="Neden kupon cikmadi? Huni analizi"
    )
    explain_parser.add_argument("--date", default=None, help="YYYY-MM-DD (varsayilan: bugun)")
    explain_parser.add_argument(
        "--days", type=int, default=1, help="Kac gun geriye donulecek (varsayilan: 1)"
    )
    explain_parser.add_argument(
        "--mode",
        choices=["guvenli", "dengeli", "value", "guzel_maclar"],
        default="dengeli",
        help="Kupon modu (varsayilan: dengeli)",
    )
    explain_parser.set_defaults(func=cmd_explain)

    daemon_parser = subparsers.add_parser(
        "daemon", parents=[parent], help="Zamanlayiciyi baslat (APScheduler)"
    )
    daemon_parser.set_defaults(func=cmd_daemon)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (DataError, ValueError, RuntimeError) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
