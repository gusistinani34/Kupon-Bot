"""Streamlit arayuzu.

Calistirma:
    streamlit run app.py

Arayuz sadece okuma yapar; manuel kupon ekleme disinda veri degistirmez.
Kupon uretimi/sonuclandirma CLI veya daemon uzerinden yapilir.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date

import pandas as pd
import streamlit as st

from kupon.config import Config, load_config
from kupon.db import (
    connect,
    get_current_bankroll,
    init_db,
    insert_coupon,
)
from kupon.leagues import LEAGUE_NAMES, league_name
from kupon.markets import MARKET_LABELS, MARKETS
from kupon.stats import (
    STATUS_LABELS,
    coupons_df,
    dashboard_stats,
    events_df,
    get_coupon_details,
    hit_summary,
    last_event,
    predictions_df,
    results_df,
)
from kupon.strategy.bankroll import compute_stake
from kupon.utils import iso_now, match_key, round_money, today_local

STATUS_COLORS = {
    "Kazandı": "background-color: #d4edda; color: #155724;",
    "Kaybetti": "background-color: #f8d7da; color: #721c24;",
    "Beklemede": "background-color: #fff3cd; color: #856404;",
    "İptal": "background-color: #e2e3e5; color: #383d41;",
}


def fmt_tl(value: float | int | None) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "-"
    text = f"{float(value):,.2f}"
    text = text.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{text} TL"


def fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "-"
    return f"%{float(value):.{digits}f}"


def connect_db(config: Config) -> sqlite3.Connection:
    conn = connect(config.app.db_path)
    init_db(conn, config.bankroll.initial)
    return conn


def show_dataframe(data, **kwargs) -> None:
    """Streamlit surumleri arasinda kucuk uyumluluk sarmalayicisi."""
    try:
        st.dataframe(data, width="stretch", hide_index=True, **kwargs)
    except TypeError:
        st.dataframe(data, **kwargs)


def style_status(frame: pd.DataFrame, column: str = "Durum"):
    try:
        return frame.style.map(
            lambda value: STATUS_COLORS.get(value, ""), subset=[column]
        )
    except AttributeError:  # eski pandas
        return frame.style.applymap(
            lambda value: STATUS_COLORS.get(value, ""), subset=[column]
        )


def render_legs(legs) -> None:
    rows = []
    for leg in legs:
        rows.append(
            {
                "Lig": leg["league_name"] or league_name(leg["league"]),
                "Saat": leg["kickoff_time"] or "-",
                "Maç": f"{leg['home_team']} - {leg['away_team']}",
                "Piyasa": MARKET_LABELS.get(leg["market"], leg["market"]),
                "Oran": f"{leg['odds']:.2f}",
                "Model %": (
                    f"%{leg['model_prob'] * 100:.1f}"
                    if leg["model_prob"] is not None
                    else "-"
                ),
                "Edge %": (
                    f"%{leg['edge'] * 100:+.1f}" if leg["edge"] is not None else "-"
                ),
                "Durum": STATUS_LABELS.get(leg["status"], leg["status"]),
                "Skor": leg["actual_score"] or "-",
                "Neden": leg["reason"] or "",
            }
        )
    frame = pd.DataFrame(rows)
    if frame.empty:
        st.info("Secim bulunmuyor.")
        return
    show_dataframe(
        frame,
        column_config={
            "Neden": st.column_config.TextColumn("Neden", width="large"),
        },
    )


def sidebar(config: Config) -> None:
    st.sidebar.title("Kupon Bot")
    conn = connect_db(config)
    try:
        bankroll = get_current_bankroll(conn)
        generate_event = last_event(conn, "generate")
        settle_event = last_event(conn, "settle")
    finally:
        conn.close()

    st.sidebar.metric("Mevcut kasa", fmt_tl(bankroll))
    st.sidebar.caption("Sanal / paper trading - gerçek bahis oynanmaz.")
    if generate_event is not None:
        st.sidebar.caption(f"Son üretim: {generate_event['ts'][:16]} - {generate_event['message'][:80]}")
    if settle_event is not None:
        st.sidebar.caption(f"Son sonuçlandırma: {settle_event['ts'][:16]}")
    st.sidebar.divider()
    st.sidebar.caption("Veri: football-data.co.uk ücretsiz CSV (API anahtarı yok)")
    st.sidebar.caption(f"Bugün: {today_local(config.app.timezone).isoformat()}")


def tab_today(config: Config) -> None:
    today = today_local(config.app.timezone)
    today_text = today.isoformat()
    conn = connect_db(config)
    try:
        coupon, legs = get_today_coupon(conn, today_text)
        predictions = predictions_df(conn, today_text)
        generate_event = last_event(conn, "generate")
    finally:
        conn.close()

    if coupon is not None:
        status_label = STATUS_LABELS.get(coupon["status"], coupon["status"])
        st.subheader(f"Bugünün kuponu (#{coupon['id']}) - {status_label}")
        potential = round_money(float(coupon["stake"]) * float(coupon["odds_snapshot"]))
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Bahis", fmt_tl(coupon["stake"]))
        col2.metric("Kupon oranı", f"{coupon['odds_snapshot']:.2f}")
        col3.metric("Potansiyel ödeme", fmt_tl(potential))
        col4.metric("Kasa (önce)", fmt_tl(coupon["bankroll_before"]))
        if coupon["payout"] is not None:
            st.caption(
                f"Sonuçlanan ödeme: {fmt_tl(coupon['payout'])} | "
                f"Sonuç oranı: {coupon['settled_odds'] or '-'} | "
                f"Not: {coupon['settlement_note'] or '-'}"
            )
        st.caption(
            "Oran ve model olasılıkları kupon oluşturulduğu anda snapshot olarak "
            "kaydedilmiştir; sonradan değiştirilemez."
        )
        render_legs(legs)
    else:
        st.subheader("Bugünün kuponu")
        st.info("Bugün için bot kuponu yok.")
        if generate_event is not None and str(generate_event["ts"])[:10] == today_text:
            st.write(f"Son üretim mesajı: **{generate_event['message']}**")
        else:
            st.write(
                "Bugün için henüz üretim çalıştırılmadı. "
                "`python main.py generate` komutunu kullanabilirsiniz."
            )

    st.divider()
    st.subheader("Bugünün model çıktıları")
    if predictions.empty:
        st.info(
            "Bugün için kayıtlı model çıktısı yok. Önce `python main.py generate` çalıştırın."
        )
        return

    rows: dict[tuple, dict] = {}
    for _, row in predictions.iterrows():
        key = (
            row["league"],
            row["league_name"],
            row["kickoff_time"],
            row["home_team"],
            row["away_team"],
            row["reliable"],
        )
        item = rows.setdefault(key, {"markets": {}, "selected": []})
        item["markets"][row["market"]] = row["model_prob"]
        if bool(row["selected"]):
            item["selected"].append(row["market"])

    league_options = sorted({key[1] for key in rows})
    chosen_leagues = st.multiselect("Lig filtresi", options=league_options, default=[])

    display_rows = []
    for key, item in sorted(
        rows.items(),
        key=lambda pair: (pair[0][1] or "", pair[0][2] or "99:99", pair[0][3]),
    ):
        league_label, _, kickoff, home, away, reliable = key
        if chosen_leagues and league_label not in chosen_leagues:
            continue
        display_rows.append(
            {
                "Lig": league_label,
                "Saat": kickoff or "-",
                "Maç": f"{home} - {away}",
                "MS1": fmt_pct(item["markets"].get("MS1", 0) * 100),
                "MS2": fmt_pct(item["markets"].get("MS2", 0) * 100),
                "KG Var": fmt_pct(item["markets"].get("KG", 0) * 100),
                "2.5 Üst": fmt_pct(item["markets"].get("O25", 0) * 100),
                "Ev 1.5 Üst": fmt_pct(item["markets"].get("H15", 0) * 100),
                "Dep 1.5 Üst": fmt_pct(item["markets"].get("A15", 0) * 100),
                "Güvenilir": "Evet" if reliable else "Hayır",
                "Seçilen": ", ".join(item["selected"]) if item["selected"] else "-",
            }
        )

    if display_rows:
        show_dataframe(pd.DataFrame(display_rows))
    else:
        st.info("Filtreye uygun maç yok.")

    odds_rows: dict[tuple, dict] = {}
    for _, row in predictions.iterrows():
        if pd.isna(row["odds"]):
            continue
        key = (row["league"], row["league_name"], row["home_team"], row["away_team"])
        odds_rows.setdefault(key, {})[row["market"]] = row["odds"]

    if odds_rows:
        with st.expander("Bugünün oranları (yalnızca ücretsiz kaynakta olan piyasalar)"):
            odds_display = []
            for key, values in sorted(odds_rows.items(), key=lambda pair: (pair[0][1], pair[0][2])):
                if chosen_leagues and key[1] not in chosen_leagues:
                    continue
                odds_display.append(
                    {
                        "Lig": key[1],
                        "Maç": f"{key[2]} - {key[3]}",
                        "MS1": f"{values['MS1']:.2f}" if "MS1" in values else "-",
                        "MS2": f"{values['MS2']:.2f}" if "MS2" in values else "-",
                        "2.5 Üst": f"{values['O25']:.2f}" if "O25" in values else "-",
                    }
                )
            if odds_display:
                show_dataframe(pd.DataFrame(odds_display))

    st.caption(
        "KG Var, Ev 1.5 Üst ve Dep 1.5 Üst olasılıkları modelde hesaplanır; "
        "ancak football-data.co.uk ücretsiz kaynağında bu piyasaların oranı "
        "bulunmadığı için bot otomatik kuponuna girmez. Manuel kupon sayfasında "
        "kendi oranınızla bu piyasaları takip edebilirsiniz."
    )


def tab_history(config: Config) -> None:
    conn = connect_db(config)
    try:
        coupons = coupons_df(conn)
        if coupons.empty:
            st.info("Henüz kupon yok.")
            return

        type_options = ["Tümü", "Bot", "Manuel"]
        status_options = ["Tümü", "Beklemede", "Kazandı", "Kaybetti", "İptal"]
        col1, col2 = st.columns(2)
        with col1:
            type_filter = st.selectbox("Tip", type_options)
        with col2:
            status_filter = st.selectbox("Durum", status_options)

        filtered = coupons.copy()
        if type_filter != "Tümü":
            filtered = filtered[filtered["type_label"] == type_filter]
        if status_filter != "Tümü":
            filtered = filtered[filtered["status_label"] == status_filter]

        if filtered.empty:
            st.info("Filtreye uygun kupon yok.")
            return

        display = pd.DataFrame(
            {
                "Tarih": filtered["coupon_date"],
                "Tip": filtered["type_label"],
                "Maç": filtered["leg_count"],
                "Oran": filtered["odds_snapshot"].map(lambda value: f"{value:.2f}"),
                "Bahis": filtered["stake"].map(fmt_tl),
                "Ödeme": filtered["payout"].map(
                    lambda value: "-" if pd.isna(value) else fmt_tl(value)
                ),
                "Kâr": filtered["profit"].map(
                    lambda value: "-" if pd.isna(value) else fmt_tl(value)
                ),
                "Durum": filtered["status_label"],
            }
        )
        show_dataframe(style_status(display))

        labels = {
            int(row["id"]): (
                f"#{int(row['id'])} - {row['coupon_date']} - "
                f"{row['status_label']} ({row['type_label']})"
            )
            for _, row in filtered.iterrows()
        }
        chosen = st.selectbox(
            "Kupon detayı",
            options=list(labels.keys()),
            format_func=lambda coupon_id: labels.get(coupon_id, str(coupon_id)),
        )
        coupon, legs = get_coupon_details(conn, int(chosen))
        if coupon is not None:
            col1, col2, col3 = st.columns(3)
            col1.metric("Bahis", fmt_tl(coupon["stake"]))
            col2.metric("Kupon oranı", f"{coupon['odds_snapshot']:.2f}")
            col3.metric(
                "Ödeme",
                "-" if coupon["payout"] is None else fmt_tl(coupon["payout"]),
            )
            st.caption(
                f"Tip: {coupon['type_label'] if 'type_label' in coupon.keys() else coupon['type']} | "
                f"Not: {coupon['note'] or '-'} | "
                f"Sonuç notu: {coupon['settlement_note'] or '-'}"
            )
            render_legs(legs)
    finally:
        conn.close()


def tab_stats(config: Config) -> None:
    conn = connect_db(config)
    try:
        stats = dashboard_stats(conn)
    finally:
        conn.close()

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Mevcut kasa", fmt_tl(stats["current_bankroll"]))
    col2.metric(
        "Kâr / ROI",
        fmt_tl(stats["profit"]),
        delta=f"%{stats['roi_pct']:.1f}",
    )
    col3.metric("Kupon isabet", fmt_pct(stats["coupon_hit_pct"]))
    col4.metric("Tekil seçim isabet", fmt_pct(stats["selection_hit_pct"]))

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Toplam kupon", stats["total_coupons"])
    col2.metric("Kazanan / kaybeden", f"{stats['won_coupons']} / {stats['lost_coupons']}")
    col3.metric("Toplam yatırılan", fmt_tl(stats["total_staked"]))
    col4.metric("Toplam ödeme", fmt_tl(stats["total_payout"]))
    col5.metric("Max drawdown", fmt_tl(stats["max_drawdown"]))

    if stats["current_bankroll"] <= config.bankroll.low_bankroll_warn:
        st.warning(
            f"Kasa düşük: {fmt_tl(stats['current_bankroll'])} "
            f"(uyarı eşiği {fmt_tl(config.bankroll.low_bankroll_warn)})."
        )

    st.subheader("Kasa zaman serisi")
    series = stats["bankroll_series"]
    if not series.empty:
        try:
            st.line_chart(series, x="ts", y="balance", height=300)
        except TypeError:
            st.line_chart(series.set_index("ts")["balance"], height=300)
        st.caption(
            "Bahisler kupon oluşturulurken kasadan düşülür; ödemeler sonuçlandığında eklenir."
        )

    st.subheader("Piyasa bazında isabet")
    breakdown = stats["market_breakdown"].copy()
    breakdown_display = pd.DataFrame(
        {
            "Piyasa": breakdown["market_label"],
            "Tutan": breakdown["won"],
            "Yatan": breakdown["lost"],
            "Beklemede": breakdown["pending"],
            "İptal": breakdown["void"],
            "İsabet": breakdown["hit_pct"].map(lambda value: fmt_pct(value)),
        }
    )
    show_dataframe(breakdown_display)

    col1, col2, col3 = st.columns(3)
    col1.metric("En uzun kazanma serisi", stats["longest_win_streak"])
    col2.metric("En uzun kaybetme serisi", stats["longest_loss_streak"])
    current = stats["current_streak"]
    current_text = (
        f"{current} kazanma"
        if current > 0
        else (f"{-current} kaybetme" if current < 0 else "-")
    )
    col3.metric("Güncel seri", current_text)
    st.caption(
        f"Sonuçlanmış kuponlarda yatırılan: {fmt_tl(stats['settled_staked'])} | "
        f"Bekleyen bahis: {fmt_tl(stats['pending_stake'])} | "
        f"İptal kupon: {stats['void_coupons']}"
    )
    st.caption(
        "ROI yalnızca sonuçlanmış kuponlar üzerinden hesaplanır. "
        "Toplam yatırılan alanı bekleyen kuponları da içerir."
    )


def tab_results(config: Config) -> None:
    conn = connect_db(config)
    try:
        result_df = results_df(conn)
        hit7 = hit_summary(conn, 7)
        hit30 = hit_summary(conn, 30)
    finally:
        conn.close()

    st.subheader("Sonuçlar (tahmin vs gerçek)")
    col1, col2, col3 = st.columns(3)
    col1.metric("Son 7 gün tahmin", hit7["n"])
    col2.metric("Son 7 gün 1X2 isabet", hit7["hit_1x2"])
    col3.metric("Son 7 gün 2.5 isabet", hit7["hit_o25"])
    col1, col2, col3 = st.columns(3)
    col1.metric("Son 30 gün tahmin", hit30["n"])
    col2.metric("Son 30 gün 1X2 isabet", hit30["hit_1x2"])
    col3.metric("Son 30 gün 2.5 isabet", hit30["hit_o25"])

    if result_df.empty:
        st.info("Henüz sonuclanmis tahmin yok. Önce `python main.py settle` çalıştırın.")
        return

    display = pd.DataFrame(
        {
            "Tarih": result_df["match_date"],
            "Maç": result_df["home_team"] + " - " + result_df["away_team"],
            "Piyasa": result_df["market"].map(
                lambda m: MARKET_LABELS.get(m, m)
            ),
            "Model %": result_df["model_pct"],
            "Gerçek Skor": result_df["actual_score"],
            "1X2": result_df["result_label"],
            "2.5": result_df["o25_label"],
        }
    )
    show_dataframe(display)
    flash = st.session_state.pop("manual_flash", None)
    if flash:
        st.success(flash)

    conn = connect_db(config)
    try:
        current_bankroll = get_current_bankroll(conn)
    finally:
        conn.close()

    st.subheader("Manuel kupon ekle")
    st.write(
        "Manuel kuponlar aynı veritabanına **manuel** etiketiyle yazılır ve "
        "bot kuponlarıyla aynı istatistiklerde görünür."
    )
    st.caption(
        "Botun sert oran filtresi (1.50 altı yasak) manuel girişlerde uyarı olarak "
        "gösterilir; kendi kuponunuzu girmekte özgürsünüz. Yine de 1.50 altı "
        "seçimlerin kupona girmemesi önerilir."
    )

    if current_bankroll < 1:
        st.error(
            f"Kasa yetersiz: {fmt_tl(current_bankroll)}. Manuel kupon eklenemez."
        )
        return

    coupon_date = st.date_input("Kupon tarihi", value=today_local(config.app.timezone))
    leg_count = int(
        st.number_input("Seçim sayısı", min_value=1, max_value=5, value=2, step=1)
    )

    legs_input = []
    for index in range(leg_count):
        with st.expander(f"Seçim {index + 1}", expanded=index < 2):
            col1, col2 = st.columns(2)
            with col1:
                league = st.selectbox(
                    "Lig",
                    options=list(LEAGUE_NAMES.keys()),
                    format_func=lambda code: f"{code} - {LEAGUE_NAMES[code]}",
                    key=f"m_league_{index}",
                )
                match_date = st.date_input(
                    "Maç tarihi", value=coupon_date, key=f"m_date_{index}"
                )
                home = st.text_input("Ev sahibi", key=f"m_home_{index}")
            with col2:
                away = st.text_input("Deplasman", key=f"m_away_{index}")
                market = st.selectbox(
                    "Piyasa",
                    options=list(MARKETS),
                    format_func=lambda code: MARKET_LABELS[code],
                    key=f"m_market_{index}",
                )
                odds = st.number_input(
                    "Oran",
                    min_value=1.01,
                    max_value=100.0,
                    value=1.80,
                    step=0.01,
                    format="%.2f",
                    key=f"m_odds_{index}",
                )
            kickoff = st.text_input(
                "Saat (SS:MM, opsiyonel)", value="", key=f"m_kickoff_{index}"
            )
            legs_input.append(
                {
                    "league": league,
                    "match_date": match_date,
                    "home": home.strip(),
                    "away": away.strip(),
                    "market": market,
                    "odds": float(odds),
                    "kickoff": kickoff.strip() or None,
                }
            )

    default_stake = compute_stake(
        current_bankroll, config.bankroll.stake_pct, config.bankroll.min_stake
    )
    if default_stake is None:
        default_stake = min(current_bankroll, 1.0)
    stake = st.number_input(
        "Bahis tutarı (TL)",
        min_value=1.0,
        max_value=float(current_bankroll),
        value=float(default_stake),
        step=1.0,
    )

    low_odds = [leg for leg in legs_input if leg["odds"] < config.filters.min_odds]
    if low_odds:
        st.warning(
            f"{len(low_odds)} seçim {config.filters.min_odds:.2f} oranın altında. "
            "Bot bu seçimleri otomatik kupona almaz; manuel kuponunuza eklenebilir."
        )
    leagues = [leg["league"] for leg in legs_input]
    if len(set(leagues)) < len(leagues):
        st.warning(
            "Aynı ligden birden fazla seçim var. Bot korelasyonu azaltmak için "
            "aynı kuponda tek lig seçimi kullanır."
        )

    if st.button("Manuel kuponu kaydet", type="primary"):
        errors: list[str] = []
        seen_matches = set()
        for index, leg in enumerate(legs_input, start=1):
            if not leg["home"] or not leg["away"]:
                errors.append(f"Seçim {index}: ev sahibi ve deplasman zorunlu.")
                continue
            key = match_key(
                leg["match_date"], leg["league"], leg["home"], leg["away"]
            )
            if key in seen_matches:
                errors.append(f"Seçim {index}: aynı maç birden fazla kez girilmiş.")
            seen_matches.add(key)
            if leg["odds"] < 1.01:
                errors.append(f"Seçim {index}: oran en az 1.01 olmalı.")

        if errors:
            for error in errors:
                st.error(error)
            return

        selections = [
            {
                "match_date": leg["match_date"].isoformat(),
                "kickoff_time": leg["kickoff"],
                "league": leg["league"],
                "league_name": LEAGUE_NAMES.get(leg["league"], leg["league"]),
                "home_team": leg["home"],
                "away_team": leg["away"],
                "market": leg["market"],
                "odds": leg["odds"],
                "model_prob": None,
                "edge": None,
                "reason": "Manuel giriş",
            }
            for leg in legs_input
        ]
        odds_snapshot = round(
            pd.Series([leg["odds"] for leg in legs_input]).prod(), 4
        )
        conn = connect_db(config)
        try:
            coupon_id, _ = insert_coupon(
                conn,
                created_at=iso_now(config.app.timezone),
                coupon_date=coupon_date.isoformat(),
                type_="manual",
                stake=float(stake),
                odds_snapshot=float(odds_snapshot),
                selections=selections,
                note="Manuel kupon",
            )
        except (ValueError, sqlite3.IntegrityError) as exc:
            st.error(f"Manuel kupon kaydedilemedi: {exc}")
            return
        finally:
            conn.close()

        st.session_state["manual_flash"] = (
            f"Manuel kupon #{coupon_id} kaydedildi. "
            f"Oran {odds_snapshot:.2f}, bahis {fmt_tl(stake)}."
        )
        st.rerun()


def tab_system(config: Config) -> None:
    st.subheader("Sistem bilgileri")
    st.markdown(
        f"""
- **Veri kaynağı:** football-data.co.uk ücretsiz CSV (API anahtarı yok, kota yok)
- **Erişim:** Önce doğrudan kaynak; engellenirse anahtarsız okuyucu fallback
- **Veritabanı:** `{config.app.db_path}`
- **Cache:** `{config.app.cache_dir}`
- **Raporlar:** `{config.app.reports_dir}`
- **Saat dilimi:** `{config.app.timezone}`
- **Filtreler:** min oran {config.filters.min_odds:.2f}, min value {config.filters.min_value:.2f}, maç başı max oran {config.filters.max_leg_odds:.2f}, kupon max oran {config.filters.max_total_odds:.2f}, kupon {config.filters.min_legs}-{config.filters.max_legs} maç
- **Kasa:** başlangıç {fmt_tl(config.bankroll.initial)}, bahis oranı %{config.bankroll.stake_pct * 100:.1f}
- **Zamanlama:** üretim {config.schedule.generate_time}, sonuçlandırma {config.schedule.settle_time}
"""
    )
    st.write(
        "Ligler: " + ", ".join(f"{code} ({name})" for code, name in LEAGUE_NAMES.items() if code in config.data.leagues)
    )

    st.subheader("Son backtest")
    reports = []
    if config.app.reports_dir.exists():
        reports = sorted(
            config.app.reports_dir.glob("backtest_*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
    if not reports:
        st.info("Henüz backtest raporu yok. `python main.py backtest` çalıştırın.")
    else:
        try:
            report = json.loads(reports[0].read_text(encoding="utf-8"))
            st.caption(
                f"Sezon {report.get('eval_season')} | "
                f"Maç {report.get('matches_evaluated')} | "
                f"Dosya: {reports[0].name}"
            )
            metric_rows = []
            for name, metric in report.get("metrics", {}).items():
                label = "1X2" if name == "1X2" else MARKET_LABELS.get(name, name)
                accuracy = metric.get("accuracy")
                metric_rows.append(
                    {
                        "Piyasa": label,
                        "n": metric.get("n"),
                        "Brier": metric.get("brier"),
                        "LogLoss": metric.get("log_loss"),
                        "İsabet": (
                            f"%{accuracy * 100:.1f}"
                            if accuracy is not None
                            else "-"
                        ),
                        "ECE": metric.get("ece"),
                    }
                )
            show_dataframe(pd.DataFrame(metric_rows))
            simulation = report.get("value_simulation", {})
            if simulation:
                st.write(
                    f"Value simülasyonu: {simulation.get('coupons', 0)} kupon, "
                    f"{simulation.get('wins', 0)} kazanan, "
                    f"ROI %{simulation.get('roi_pct', 0):.2f}, "
                    f"kasa {fmt_tl(simulation.get('initial_bankroll', 0))} -> "
                    f"{fmt_tl(simulation.get('final_bankroll', 0))}"
                )
            for warning in report.get("warnings", []):
                st.warning(warning)
        except (json.JSONDecodeError, OSError) as exc:
            st.error(f"Backtest raporu okunamadı: {exc}")

    st.subheader("Son olaylar")
    conn = connect_db(config)
    try:
        events = events_df(conn, limit=50)
    finally:
        conn.close()
    if events.empty:
        st.info("Henüz olay kaydı yok.")
    else:
        show_dataframe(
            events.rename(
                columns={
                    "ts": "Zaman",
                    "level": "Seviye",
                    "action": "Aksiyon",
                    "message": "Mesaj",
                }
            )[["Zaman", "Seviye", "Aksiyon", "Mesaj"]]
        )

    st.subheader("Veri cache")
    cache_files = []
    if config.app.cache_dir.exists():
        cache_files = [path for path in config.app.cache_dir.glob("*") if path.is_file()]
    total_mb = sum(path.stat().st_size for path in cache_files) / (1024 * 1024)
    st.write(f"{len(cache_files)} dosya, {total_mb:.2f} MB")
    if cache_files:
        latest = max(cache_files, key=lambda path: path.stat().st_mtime)
        st.caption(f"Son güncellenen cache dosyası: {latest.name}")

    st.subheader("Komutlar")
    st.code(
        "python main.py update-data\n"
        "python main.py generate\n"
        "python main.py generate --dry-run\n"
        "python main.py settle\n"
        "python main.py backtest\n"
        "python main.py stats\n"
        "python main.py daemon\n"
        "streamlit run app.py",
        language="powershell",
    )


def main() -> None:
    st.set_page_config(
        page_title="Kupon Bot - Sanal Tahmin",
        layout="wide",
    )
    config = load_config()

    st.title("Kupon Bot - Günün Bahis Tahminleri (Sanal)")
    st.caption(
        "Bu uygulama tamamen sanal/paper trading amaçlıdır. Gerçek bahis oynamaz, "
        "para yatırmaz; yatırım tavsiyesi değildir. Ücretli API/abonelik kullanılmaz."
    )

    sidebar(config)

    today_tab, history_tab, stats_tab, results_tab, manual_tab, system_tab = st.tabs(
        [
            "Bugün",
            "Geçmiş Kuponlar",
            "İstatistikler",
            "Sonuçlar",
            "Manuel Kupon",
            "Sistem",
        ]
    )
    with today_tab:
        tab_today(config)
    with history_tab:
        tab_history(config)
    with stats_tab:
        tab_stats(config)
    with results_tab:
        tab_results(config)
    with manual_tab:
        tab_manual(config)
    with system_tab:
        tab_system(config)

    st.divider()
    st.caption(
        "Model bir olasılık tahminidir; kesin sonuç değildir. Geçmiş performans "
        "gelecek sonuçları garanti etmez. Gerçek parayla bahis oynamayın."
    )


if __name__ == "__main__":
    main()
