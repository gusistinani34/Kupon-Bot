"""Kupon Bot masaüstü arayüzü (Tkinter).

Çalıştırma:
    python gui.py

.exe üretimi:
    powershell -ExecutionPolicy Bypass -File build_exe.ps1

Bu arayüz tamamen sanal / paper trading içindir. Gerçek bahis oynamaz,
para yatırmaz, hiçbir ücretli API kullanmaz.
"""

from __future__ import annotations

import logging
import os
import queue
import shutil
import sqlite3
import sys
import threading
import traceback
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from kupon.config import BUNDLE_ROOT, PROJECT_ROOT, Config, load_config
from kupon.data.cache import DataError
from kupon.data.football_data_uk import FootballDataUkProvider
from kupon.db import (
    connect,
    get_current_bankroll,
    init_db,
    insert_coupon,
    update_selection_result,
)
from kupon.engine.predictor import Predictor
from kupon.generate import GenerateResult, generate_daily_coupon, generate_live_coupon
from kupon.leagues import FEATURED_LEAGUES, LEAGUE_NAMES, league_name
from kupon.logging_setup import setup_logging
from kupon.markets import ALL_MARKETS, MARKET_LABELS, market_won
from kupon.odds import estimate_odds
from kupon.settlement import SettleSummary, finalize_coupon, settle_pending
from kupon.stats import (
    SOURCE_LABELS,
    STATUS_LABELS,
    coupons_df,
    dashboard_stats,
    events_df,
    get_coupon_details,
    hit_summary,
    last_event,
    match_predictions_from_db,
    upcoming_matches_from_predictions,
    results_df,
)
from kupon.utils import iso_now, match_key, recent_season_codes, today_local

APP_TITLE = "Kupon Bot - Sanal Kupon Stüdyosu"
BG = "#0b1220"
PANEL = "#111c2e"
PANEL_2 = "#18263d"
BORDER = "#26364f"
TEXT = "#e5edf8"
MUTED = "#93a4bd"
GREEN = "#22c55e"
GREEN_DARK = "#16a34a"
ORANGE = "#f59e0b"
ORANGE_DARK = "#d97706"
BLUE = "#38bdf8"
RED = "#ef4444"
SOFT_GREEN = "#86efac"
SOFT_RED = "#fca5a5"
SOFT_YELLOW = "#fde68a"


def bootstrap_frozen_data() -> None:
    """Tek dosyalık .exe ilk açılışta paket içindeki cache/config'i çıkarır."""
    if not getattr(sys, "frozen", False):
        return
    config_source = BUNDLE_ROOT / "config.toml"
    config_target = PROJECT_ROOT / "config.toml"
    try:
        if config_source.exists() and not config_target.exists():
            shutil.copy2(config_source, config_target)
        cache_source = BUNDLE_ROOT / "data" / "cache"
        cache_target = PROJECT_ROOT / "data" / "cache"
        if cache_source.exists() and not cache_target.exists():
            shutil.copytree(cache_source, cache_target)
    except OSError:
        # Cache kopyalanamazsa uygulama yine çalışır; veriler yeniden indirilir.
        pass


def fmt_money(value: float | int | None) -> str:
    if value is None:
        return "-"
    text = f"{float(value):,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "-"
    return f"%{float(value):.{digits}f}"


def fmt_odds(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{float(value):.2f}"


def status_tag(status: str) -> str:
    return status if status in {"won", "lost", "pending", "void"} else "pending"


def make_card(parent: tk.Misc, title: str) -> tuple[tk.Frame, tk.Label]:
    frame = tk.Frame(
        parent,
        bg=PANEL,
        padx=14,
        pady=10,
        highlightthickness=1,
        highlightbackground=BORDER,
    )
    label = tk.Label(
        frame,
        text=title,
        font=("Segoe UI", 9),
        fg=MUTED,
        bg=PANEL,
        anchor="w",
    )
    value = tk.Label(
        frame,
        text="-",
        font=("Segoe UI", 15, "bold"),
        fg=TEXT,
        bg=PANEL,
        anchor="w",
    )
    label.pack(fill="x")
    value.pack(fill="x", pady=(2, 0))
    return frame, value


class DetailPanel(tk.Frame):
    """Seçilen kuponun bacaklarını ve gerekçesini gösteren panel."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str = "Kupon detayı",
        manual_callback: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        self.reasons: dict[str, str] = {}
        self.leg_ids: dict[str, int] = {}
        self.manual_callback = manual_callback
        self.info_var = tk.StringVar(value="Detay için bir kupon seçin.")

        top = tk.Frame(self, bg=PANEL)
        top.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(
            top,
            text=title,
            font=("Segoe UI", 10, "bold"),
            fg=TEXT,
            bg=PANEL,
            anchor="w",
        ).pack(side="left")
        tk.Label(
            top,
            textvariable=self.info_var,
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=PANEL,
            anchor="e",
        ).pack(side="right")

        columns = ("league", "time", "match", "market", "odds", "prob", "status", "score")
        self.tree = ttk.Treeview(
            self,
            columns=columns,
            show="headings",
            height=4,
            selectmode="browse",
        )
        headings = {
            "league": ("Lig", 150),
            "time": ("Saat", 55),
            "match": ("Maç", 300),
            "market": ("Piyasa", 175),
            "odds": ("Oran", 60),
            "prob": ("Model %", 70),
            "status": ("Durum", 85),
            "score": ("Skor", 60),
        }
        for key, (label, width) in headings.items():
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, anchor="w" if key in {"league", "match", "market"} else "center")
        self.tree.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.tree.bind("<<TreeviewSelect>>", self._show_reason)

        tk.Label(
            self,
            text="Seçim gerekçesi",
            font=("Segoe UI", 8),
            fg=MUTED,
            bg=PANEL,
            anchor="w",
        ).pack(fill="x", padx=12)
        self.reason_text = tk.Text(
            self,
            height=3,
            wrap="word",
            bg=PANEL_2,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            font=("Segoe UI", 9),
        )
        self.reason_text.pack(fill="x", padx=12, pady=(0, 6))
        self.reason_text.configure(state="disabled")
        if self.manual_callback is not None:
            tk.Button(
                self,
                text="Manuel sonuç gir",
                command=self._manual,
                bg=PANEL_2,
                fg=TEXT,
                activebackground=BORDER,
                activeforeground=TEXT,
                relief="flat",
                bd=0,
                padx=12,
                pady=6,
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
            ).pack(anchor="e", padx=12, pady=(0, 10))

    def _manual(self) -> None:
        if self.manual_callback is None:
            return
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Manuel sonuç", "Önce bir seçim satırı seçin.")
            return
        leg_id = self.leg_ids.get(selection[0])
        if leg_id is not None:
            self.manual_callback(leg_id)

    def _show_reason(self, _event=None) -> None:
        selection = self.tree.selection()
        reason = self.reasons.get(selection[0], "") if selection else ""
        self.reason_text.configure(state="normal")
        self.reason_text.delete("1.0", "end")
        self.reason_text.insert("1.0", reason or "Gerekçe kaydı yok.")
        self.reason_text.configure(state="disabled")

    def clear(self) -> None:
        self.info_var.set("Detay için bir kupon seçin.")
        self.reasons.clear()
        self.leg_ids.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._show_reason()

    def show(self, coupon: sqlite3.Row, legs: list[sqlite3.Row]) -> None:
        source = SOURCE_LABELS.get(str(coupon["source"]), str(coupon["source"]))
        status = STATUS_LABELS.get(str(coupon["status"]), str(coupon["status"]))
        payout = "-" if coupon["payout"] is None else fmt_money(coupon["payout"])
        self.info_var.set(
            f"#{coupon['id']} | {coupon['coupon_date']} | {source} | {status} | "
            f"Oran {fmt_odds(coupon['odds_snapshot'])} | Bahis {fmt_money(coupon['stake'])} | "
            f"Ödeme {payout}"
        )
        self.reasons.clear()
        self.leg_ids.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        for leg in legs:
            leg_status = STATUS_LABELS.get(str(leg["status"]), str(leg["status"]))
            model_prob = (
                f"%{float(leg['model_prob']) * 100:.1f}"
                if leg["model_prob"] is not None
                else "-"
            )
            market_text = MARKET_LABELS.get(str(leg["market"]), str(leg["market"]))
            try:
                if str(leg["odds_source"]) == "tahmini":
                    market_text += " (Tahmini)"
                elif str(leg["odds_source"]) == "manuel":
                    market_text += " (Manuel)"
            except (IndexError, KeyError):
                pass
            item = self.tree.insert(
                "",
                "end",
                values=(
                    leg["league_name"] or league_name(str(leg["league"])),
                    leg["kickoff_time"] or "-",
                    f"{leg['home_team']} - {leg['away_team']}",
                    market_text,
                    fmt_odds(leg["odds"]),
                    model_prob,
                    leg_status,
                    leg["actual_score"] or "-",
                ),
                tags=(status_tag(str(leg["status"])),),
            )
            reason_text = str(leg["reason"] or "")
            try:
                if leg["result_note"]:
                    reason_text += f"\nSonuç notu: {leg['result_note']}"
            except (IndexError, KeyError):
                pass
            self.reasons[item] = reason_text
            self.leg_ids[item] = int(leg["id"])
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])
            self._show_reason()
        else:
            self._show_reason()


class KuponApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        bootstrap_frozen_data()
        self.config: Config = load_config()
        self.logger = setup_logging(self.config.app.log_dir, self.config.app.log_level)
        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.cancel_event = threading.Event()
        self.action_buttons: list[tk.Button] = []
        self.home_coupons = None
        self.archive_coupons = None
        self.archive_map: dict[int, sqlite3.Row] = {}
        self.mode_var = tk.StringVar(value="Dengeli")
        self.tier2_var = tk.BooleanVar(value=self.config.filters.tier2_enabled)
        self.league_filter_var = tk.StringVar(value="Tümü")
        self.matches_data: list[dict] = []
        self.manual_legs: list[dict] = []

        self.title(APP_TITLE)
        self.geometry("1280x860")
        self.minsize(1080, 720)
        self.configure(bg=BG)

        conn = connect(self.config.app.db_path)
        try:
            init_db(conn, self.config.bankroll.initial)
        finally:
            conn.close()

        self._build_style()
        self._build_layout()
        self.refresh_all()
        self.log("Arayüz hazır. Sanal / paper trading; gerçek para kullanılmaz.")
        if self.config.settlement.auto_settle_on_start:
            self.after(2500, lambda: self._auto_settle(silent=True))
        self.after(
            max(1, self.config.settlement.auto_settle_interval_minutes) * 60_000,
            self._auto_settle_tick,
        )

    # ------------------------------------------------------------------ stil
    def _build_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=PANEL,
            foreground=MUTED,
            padding=(16, 9),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", PANEL_2)],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            foreground=TEXT,
            rowheight=27,
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=PANEL_2,
            foreground=MUTED,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", "#2b4a72")],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "TCombobox",
            fieldbackground=PANEL_2,
            background=PANEL_2,
            foreground=TEXT,
            arrowcolor=TEXT,
        )
        style.configure("TProgressbar", background=GREEN, troughcolor=PANEL_2)
        self.style = style

    # --------------------------------------------------------------- yerleşim
    def _build_layout(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = tk.Frame(self, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 8))
        header.grid_columnconfigure(0, weight=1)

        title_block = tk.Frame(header, bg=BG)
        title_block.grid(row=0, column=0, sticky="w")
        tk.Label(
            title_block,
            text="KUPON BOT",
            font=("Segoe UI", 22, "bold"),
            fg=TEXT,
            bg=BG,
        ).pack(anchor="w")
        tk.Label(
            title_block,
            text="Günlük ve canlı maçlar için sanal kupon stüdyosu",
            font=("Segoe UI", 10),
            fg=MUTED,
            bg=BG,
        ).pack(anchor="w")

        bank_block = tk.Frame(header, bg=PANEL, padx=18, pady=10, highlightthickness=1, highlightbackground=BORDER)
        bank_block.grid(row=0, column=1, sticky="e")
        tk.Label(
            bank_block,
            text="SANAL KASA",
            font=("Segoe UI", 8),
            fg=MUTED,
            bg=PANEL,
        ).pack(anchor="e")
        self.bankroll_label = tk.Label(
            bank_block,
            text="-",
            font=("Segoe UI", 19, "bold"),
            fg=GREEN,
            bg=PANEL,
        )
        self.bankroll_label.pack(anchor="e")
        self.date_label = tk.Label(
            bank_block,
            text="",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=PANEL,
        )
        self.date_label.pack(anchor="e")

        self.notebook = ttk.Notebook(self)
        self.notebook.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 8))

        self.tab_home = tk.Frame(self.notebook, bg=BG)
        self.tab_matches = tk.Frame(self.notebook, bg=BG)
        self.tab_archive = tk.Frame(self.notebook, bg=BG)
        self.tab_stats = tk.Frame(self.notebook, bg=BG)
        self.tab_system = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(self.tab_home, text="Kupon Merkezi")
        self.notebook.add(self.tab_matches, text="Maçlar")
        self.notebook.add(self.tab_archive, text="Arşiv")
        self.notebook.add(self.tab_stats, text="İstatistikler")
        self.notebook.add(self.tab_system, text="Sistem")

        self._build_home_tab()
        self._build_matches_tab()
        self._build_archive_tab()
        self._build_stats_tab()
        self._build_system_tab()

        self.banner_var = tk.StringVar(value="")
        self.banner_label = tk.Label(
            self,
            textvariable=self.banner_var,
            font=("Segoe UI", 9, "bold"),
            fg=SOFT_RED,
            bg=BG,
            anchor="w",
        )
        self.banner_label.grid(row=2, column=0, sticky="ew", padx=20)
        self.banner_label.grid_remove()

        status_bar = tk.Frame(self, bg=BG)
        status_bar.grid(row=3, column=0, sticky="ew", padx=20, pady=(0, 12))
        status_bar.grid_columnconfigure(0, weight=1)
        self.status_var = tk.StringVar(value="Hazır.")
        self.status_label = tk.Label(
            status_bar,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(status_bar, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e")

    def _build_home_tab(self) -> None:
        frame = self.tab_home
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        button_row = tk.Frame(frame, bg=BG)
        button_row.grid(row=0, column=0, sticky="ew", pady=(12, 4))

        self.daily_button = self._action_button(
            button_row,
            "KUPON YAP",
            self.on_generate_daily,
            GREEN,
            GREEN_DARK,
        )
        self.daily_button.pack(side="left", padx=(0, 10))
        self.live_button = self._action_button(
            button_row,
            "CANLI MAÇLARA KUPON YAP",
            self.on_generate_live,
            ORANGE,
            ORANGE_DARK,
        )
        self.live_button.pack(side="left", padx=(0, 10))
        tk.Label(
            button_row,
            text="Mod:",
            font=("Segoe UI", 9, "bold"),
            fg=MUTED,
            bg=BG,
        ).pack(side="left", padx=(0, 4))
        self.mode_box = ttk.Combobox(
            button_row,
            textvariable=self.mode_var,
            values=["Garanti", "Dengeli", "Agresif", "Nominal", "Gol Kuponu"],
            state="readonly",
            width=10,
        )
        self.mode_box.pack(side="left", padx=(0, 12))
        self.tier2_check = tk.Checkbutton(
            button_row,
            text="Tier-2 ligler",
            variable=self.tier2_var,
            bg=BG,
            fg=TEXT,
            selectcolor=PANEL_2,
            activebackground=BG,
            activeforeground=TEXT,
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self.tier2_check.pack(side="left", padx=(0, 12))

        # CPU kullanımı ayarı
        tk.Label(
            button_row,
            text="CPU Çekirdek:",
            font=("Segoe UI", 9, "bold"),
            fg=MUTED,
            bg=BG,
        ).pack(side="left", padx=(0, 4))
        self.cpu_workers_var = tk.IntVar(value=min(8, self.config.data.max_workers))
        self.cpu_scale = tk.Scale(
            button_row,
            from_=1,
            to=8,
            orient="horizontal",
            variable=self.cpu_workers_var,
            length=120,
            bg=BG,
            fg=TEXT,
            highlightthickness=0,
            troughcolor=PANEL_2,
            activebackground=GREEN,
            font=("Segoe UI", 8),
            showvalue=True,
            command=lambda _: self._on_cpu_workers_change(),
        )
        self.cpu_scale.pack(side="left", padx=(0, 12))
        self.cpu_label = tk.Label(
            button_row,
            text=f"{self.cpu_workers_var.get()}/8 çekirdek",
            font=("Segoe UI", 9, "bold"),
            fg=BLUE,
            bg=BG,
        )
        self.cpu_label.pack(side="left", padx=(0, 12))

        self.settle_button = self._secondary_button(
            button_row, "Sonuçları Güncelle", self.on_settle
        )
        self.settle_button.pack(side="left", padx=(0, 8))
        self.data_button = self._secondary_button(
            button_row, "Verileri Güncelle", self.on_update_data
        )
        self.data_button.pack(side="left")
        self.cancel_button = tk.Button(
            button_row,
            text="İptal",
            command=self.on_cancel,
            bg=RED,
            fg="#07111f",
            activebackground="#b91c1c",
            activeforeground="#07111f",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=14,
            pady=9,
            cursor="hand2",
            state="disabled",
        )
        self.cancel_button.pack(side="right")

        info_text = (
            "KUPON YAP: önce bekleyen sonuçlar hızlıca güncellenir, sonra bugünün "
            "henüz başlamamış maçlarından 2-3 maçlık günlük kupon kurulur. "
            "CANLI MAÇLARA KUPON YAP: son "
            f"{self.config.live.strict_window_minutes} dakikada başlamış maçlardan kupon kurar; "
            "gerçek canlı oran yoktur, maç öncesi oran kullanılır ve bu dürüstçe gösterilir. "
            "Tier-2 ligler varsayılan olarak geri plandadır; işaretlerseniz öne çıkar. "
            "Aynı maç ikinci kez kullanılmaz."
        )
        tk.Label(
            frame,
            text=info_text,
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
            wraplength=1100,
            justify="left",
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", pady=(4, 10))

        cards = tk.Frame(frame, bg=BG)
        cards.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        for index in range(4):
            cards.grid_columnconfigure(index, weight=1, uniform="card")
        card_specs = [
            ("Mevcut Kasa", "bankroll"),
            ("Bugünkü Kupon", "today"),
            ("Toplam Kupon", "total"),
            ("Kupon İsabet", "hit"),
        ]
        self.home_cards: dict[str, tk.Label] = {}
        for index, (title, key) in enumerate(card_specs):
            card, value = make_card(cards, title)
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            self.home_cards[key] = value

        body = tk.Frame(frame, bg=BG)
        body.grid(row=3, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        tk.Label(
            body,
            text="Bugünün kuponları",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))

        columns = ("id", "date", "source", "legs", "odds", "stake", "status")
        self.home_tree = ttk.Treeview(
            body, columns=columns, show="headings", height=7, selectmode="browse"
        )
        headings = {
            "id": ("#", 55),
            "date": ("Tarih", 100),
            "source": ("Tip", 90),
            "legs": ("Maç", 60),
            "odds": ("Oran", 75),
            "stake": ("Bahis", 115),
            "status": ("Durum", 95),
        }
        for key, (label, width) in headings.items():
            self.home_tree.heading(key, text=label)
            self.home_tree.column(
                key,
                width=width,
                anchor="w" if key in {"date", "source"} else "center",
            )
        self._configure_tree_tags(self.home_tree)
        self.home_tree.grid(row=1, column=0, sticky="nsew")
        self.home_tree.bind("<<TreeviewSelect>>", self._on_home_select)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.home_tree.yview)
        self.home_tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=1, column=1, sticky="ns")

        self.home_detail = DetailPanel(
            body, "Kupon detayı", manual_callback=self._manual_result
        )
        self.home_detail.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))

    def _build_matches_tab(self) -> None:
        frame = self.tab_matches
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=3)
        frame.grid_rowconfigure(5, weight=1)

        top = tk.Frame(frame, bg=BG)
        top.grid(row=0, column=0, sticky="ew", pady=(12, 6))
        tk.Label(
            top,
            text="Yaklaşan maçlar (bugün + yarın)",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).pack(side="left")
        tk.Label(
            top,
            text="Lig:",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
        ).pack(side="left", padx=(16, 4))
        self.league_filter = ttk.Combobox(
            top,
            textvariable=self.league_filter_var,
            values=["Tümü", *LEAGUE_NAMES.values()],
            state="readonly",
            width=10,
        )
        self.league_filter.pack(side="left")
        self.league_filter.bind("<<ComboboxSelected>>", lambda _e: self._render_matches())
        self.matches_button = self._secondary_button(
            top, "Maçları Yükle", self.on_load_matches
        )
        self.matches_button.pack(side="right")

        tk.Label(
            frame,
            text=(
                "Kaynakta yalnızca 1X2 ve 2.5 Üst/Alt gerçek oranı vardır. "
                "Bir maça çift tıklayıp tüm piyasa olasılıklarını görebilir, "
                "kendi oranınızı girip manuel kupona ekleyebilirsiniz. "
                "★ = popüler/büyük maç."
            ),
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
            anchor="w",
            justify="left",
            wraplength=1150,
        ).grid(row=1, column=0, sticky="ew", pady=(0, 8))

        columns = ("big", "league", "date", "time", "match", "ms1", "msx", "ms2", "o25", "u25")
        self.matches_tree = ttk.Treeview(
            frame, columns=columns, show="headings", height=12, selectmode="browse"
        )
        headings = {
            "big": ("★", 30),
            "league": ("Lig", 165),
            "date": ("Tarih", 95),
            "time": ("Saat", 60),
            "match": ("Maç", 320),
            "ms1": ("MS1", 65),
            "msx": ("MSX", 65),
            "ms2": ("MS2", 65),
            "o25": ("2.5 Üst", 70),
            "u25": ("2.5 Alt", 70),
        }
        for key, (label, width) in headings.items():
            self.matches_tree.heading(key, text=label)
            self.matches_tree.column(
                key,
                width=width,
                anchor="w" if key in {"league", "match"} else "center",
            )
        self.matches_tree.grid(row=2, column=0, sticky="nsew")
        self.matches_tree.bind("<Double-1>", lambda _e: self.on_match_detail())
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.matches_tree.yview)
        self.matches_tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=2, column=1, sticky="ns")

        detail_row = tk.Frame(frame, bg=BG)
        detail_row.grid(row=3, column=0, sticky="ew", pady=(6, 10))
        self.match_detail_button = self._secondary_button(
            detail_row, "Maç Detayı / Manuel Oran", self.on_match_detail
        )
        self.match_detail_button.pack(side="left")

        tk.Label(
            frame,
            text="Manuel kupon sepeti",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=4, column=0, sticky="w", pady=(0, 4))

        basket_columns = ("match", "market", "odds", "source")
        self.manual_tree = ttk.Treeview(
            frame, columns=basket_columns, show="headings", height=4, selectmode="browse"
        )
        basket_headings = {
            "match": ("Maç", 360),
            "market": ("Piyasa", 240),
            "odds": ("Oran", 80),
            "source": ("Oran Kaynağı", 130),
        }
        for key, (label, width) in basket_headings.items():
            self.manual_tree.heading(key, text=label)
            self.manual_tree.column(
                key,
                width=width,
                anchor="w" if key in {"match", "market"} else "center",
            )
        self.manual_tree.grid(row=5, column=0, sticky="nsew")

        basket_actions = tk.Frame(frame, bg=BG)
        basket_actions.grid(row=6, column=0, sticky="ew", pady=(6, 0))
        self.manual_total_label = tk.Label(
            basket_actions,
            text="Sepet boş.",
            font=("Segoe UI", 9, "bold"),
            fg=MUTED,
            bg=BG,
            anchor="w",
        )
        self.manual_total_label.pack(side="left")
        self.manual_remove_button = self._secondary_button(
            basket_actions, "Seçimi Çıkar", self.on_remove_manual_leg
        )
        self.manual_remove_button.pack(side="right", padx=(8, 0))
        self.manual_save_button = self._secondary_button(
            basket_actions, "Manuel Kuponu Kaydet", self.on_save_manual_coupon
        )
        self.manual_save_button.pack(side="right")

    def _build_archive_tab(self) -> None:
        frame = self.tab_archive
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        cards = tk.Frame(frame, bg=BG)
        cards.grid(row=0, column=0, sticky="ew", pady=(12, 8))
        specs = [
            ("Toplam Kupon", "total"),
            ("Kazandı", "won"),
            ("Kaybetti", "lost"),
            ("Beklemede", "pending"),
            ("İptal", "void"),
            ("İsabet", "hit"),
        ]
        for index in range(len(specs)):
            cards.grid_columnconfigure(index, weight=1, uniform="archive")
        self.archive_cards: dict[str, tk.Label] = {}
        for index, (title, key) in enumerate(specs):
            card, value = make_card(cards, title)
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            self.archive_cards[key] = value

        filters = tk.Frame(frame, bg=BG)
        filters.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        tk.Label(
            filters,
            text="Tip:",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
        ).pack(side="left")
        self.source_filter = ttk.Combobox(
            filters,
            values=["Tümü", "Günlük", "Canlı", "Manuel"],
            state="readonly",
            width=12,
        )
        self.source_filter.set("Tümü")
        self.source_filter.pack(side="left", padx=(6, 16))
        self.source_filter.bind("<<ComboboxSelected>>", lambda _e: self._fill_archive())
        tk.Label(
            filters,
            text="Durum:",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
        ).pack(side="left")
        self.status_filter = ttk.Combobox(
            filters,
            values=["Tümü", "Beklemede", "Kazandı", "Kaybetti", "İptal"],
            state="readonly",
            width=14,
        )
        self.status_filter.set("Tümü")
        self.status_filter.pack(side="left", padx=(6, 16))
        self.status_filter.bind("<<ComboboxSelected>>", lambda _e: self._fill_archive())
        refresh = self._secondary_button(filters, "Yenile", self.refresh_all)
        refresh.pack(side="left")
        pending_settle = self._secondary_button(
            filters, "Sadece bekleyenleri güncelle", self.on_settle
        )
        pending_settle.pack(side="left", padx=(8, 0))

        tk.Label(
            frame,
            text="Geçmiş kuponlar",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(0, 4))

        columns = ("id", "date", "source", "legs", "odds", "stake", "payout", "profit", "status")
        self.archive_tree = ttk.Treeview(
            frame, columns=columns, show="headings", height=11, selectmode="browse"
        )
        headings = {
            "id": ("#", 55),
            "date": ("Tarih", 100),
            "source": ("Tip", 90),
            "legs": ("Maç", 60),
            "odds": ("Oran", 75),
            "stake": ("Bahis", 110),
            "payout": ("Ödeme", 110),
            "profit": ("Kâr", 110),
            "status": ("Durum", 95),
        }
        for key, (label, width) in headings.items():
            self.archive_tree.heading(key, text=label)
            self.archive_tree.column(
                key,
                width=width,
                anchor="w" if key in {"date", "source"} else "center",
            )
        self._configure_tree_tags(self.archive_tree)
        self.archive_tree.grid(row=3, column=0, sticky="nsew")
        self.archive_tree.bind("<<TreeviewSelect>>", self._on_archive_select)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.archive_tree.yview)
        self.archive_tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=3, column=1, sticky="ns")

        self.archive_detail = DetailPanel(
            frame, "Arşiv kupon detayı", manual_callback=self._manual_result
        )
        self.archive_detail.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(10, 0))

    def _build_stats_tab(self) -> None:
        frame = self.tab_stats
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        cards = tk.Frame(frame, bg=BG)
        cards.grid(row=0, column=0, sticky="ew", pady=(12, 8))
        specs = [
            ("Mevcut Kasa", "bankroll"),
            ("Kâr / Zarar", "profit"),
            ("ROI", "roi"),
            ("Kupon İsabet", "coupon_hit"),
            ("Tekil Seçim İsabet", "selection_hit"),
            ("Max Drawdown", "drawdown"),
        ]
        for index in range(len(specs)):
            cards.grid_columnconfigure(index, weight=1, uniform="stats")
        self.stats_cards: dict[str, tk.Label] = {}
        for index, (title, key) in enumerate(specs):
            card, value = make_card(cards, title)
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            self.stats_cards[key] = value

        tk.Label(
            frame,
            text="Piyasa bazında isabet",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(4, 4))

        columns = ("market", "won", "lost", "pending", "void", "hit")
        self.market_tree = ttk.Treeview(
            frame, columns=columns, show="headings", height=8
        )
        headings = {
            "market": ("Piyasa", 230),
            "won": ("Tutan", 80),
            "lost": ("Yatan", 80),
            "pending": ("Beklemede", 90),
            "void": ("İptal", 80),
            "hit": ("İsabet", 90),
        }
        for key, (label, width) in headings.items():
            self.market_tree.heading(key, text=label)
            self.market_tree.column(
                key, width=width, anchor="w" if key == "market" else "center"
            )
        self.market_tree.grid(row=2, column=0, sticky="nsew")

        self.stats_note = tk.Label(
            frame,
            text="",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
            anchor="w",
            justify="left",
            wraplength=1100,
        )
        self.stats_note.grid(row=3, column=0, sticky="ew", pady=(8, 0))

        # Sonuçlar görünümü
        tk.Label(
            frame,
            text="Sonuçlar (tahmin vs gerçek)",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=4, column=0, sticky="w", pady=(12, 4))

        result_columns = ("date", "match", "market", "model_pct", "actual", "result_1x2", "result_o25")
        self.result_tree = ttk.Treeview(
            frame, columns=result_columns, show="headings", height=6
        )
        result_headings = {
            "date": ("Tarih", 90),
            "match": ("Maç", 260),
            "market": ("Piyasa", 120),
            "model_pct": ("Model %", 70),
            "actual": ("Gerçek Skor", 90),
            "result_1x2": ("1X2", 50),
            "result_o25": ("2.5", 50),
        }
        for key, (label, width) in result_headings.items():
            self.result_tree.heading(key, text=label)
            self.result_tree.column(
                key, width=width, anchor="w" if key in {"match", "market"} else "center"
            )
        self.result_tree.grid(row=5, column=0, sticky="ew", pady=(0, 8))

        hit_frame = tk.Frame(frame, bg=BG)
        hit_frame.grid(row=6, column=0, sticky="ew", pady=(0, 8))
        self.hit_7_label = tk.Label(
            hit_frame, text="", font=("Segoe UI", 9), fg=MUTED, bg=BG, anchor="w"
        )
        self.hit_7_label.pack(side="left", padx=(0, 20))
        self.hit_30_label = tk.Label(
            hit_frame, text="", font=("Segoe UI", 9), fg=MUTED, bg=BG, anchor="w"
        )
        self.hit_30_label.pack(side="left")

    def _build_system_tab(self) -> None:
        frame = self.tab_system
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        button_row = tk.Frame(frame, bg=BG)
        button_row.grid(row=0, column=0, sticky="ew", pady=(12, 8))
        self.system_data_button = self._secondary_button(
            button_row, "Verileri Güncelle", self.on_update_data
        )
        self.system_data_button.pack(side="left", padx=(0, 8))
        self.system_settle_button = self._secondary_button(
            button_row, "Sonuçları Güncelle", self.on_settle
        )
        self.system_settle_button.pack(side="left", padx=(0, 8))
        self.folder_button = self._secondary_button(
            button_row, "Klasörü Aç", self.on_open_folder
        )
        self.folder_button.pack(side="left")

        # CPU / Performans monitörü
        perf_row = tk.Frame(frame, bg=BG)
        perf_row.grid(row=0, column=1, sticky="e", pady=(12, 8))
        self.cpu_usage_label = tk.Label(
            perf_row,
            text="CPU: %0  |  RAM: 0 MB  |  İş Parçacığı: 0",
            font=("Segoe UI", 9, "bold"),
            fg=BLUE,
            bg=BG,
        )
        self.cpu_usage_label.pack(side="right", padx=(0, 12))
        self._start_cpu_monitor()

        self.system_text = tk.Text(
            frame,
            height=11,
            wrap="word",
            bg=PANEL,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            padx=12,
            pady=10,
            font=("Segoe UI", 9),
        )
        self.system_text.grid(row=1, column=0, sticky="ew")
        self.system_text.configure(state="disabled")

        tk.Label(
            frame,
            text="Son olaylar",
            font=("Segoe UI", 11, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(10, 4))

        events_frame = tk.Frame(frame, bg=BG)
        events_frame.grid(row=3, column=0, sticky="nsew")
        events_frame.grid_columnconfigure(0, weight=1)
        events_frame.grid_rowconfigure(0, weight=1)
        columns = ("ts", "level", "action", "message")
        self.events_tree = ttk.Treeview(
            events_frame, columns=columns, show="headings", height=7
        )
        headings = {
            "ts": ("Zaman", 150),
            "level": ("Seviye", 70),
            "action": ("Aksiyon", 90),
            "message": ("Mesaj", 700),
        }
        for key, (label, width) in headings.items():
            self.events_tree.heading(key, text=label)
            self.events_tree.column(key, width=width, anchor="w")
        self.events_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(events_frame, orient="vertical", command=self.events_tree.yview)
        self.events_tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0, column=1, sticky="ns")

        tk.Label(
            frame,
            text="Uygulama günlüğü",
            font=("Segoe UI", 10, "bold"),
            fg=TEXT,
            bg=BG,
            anchor="w",
        ).grid(row=4, column=0, sticky="w", pady=(10, 4))
        self.log_text = tk.Text(
            frame,
            height=6,
            wrap="word",
            bg="#08101c",
            fg=MUTED,
            relief="flat",
            bd=0,
            padx=10,
            pady=8,
            font=("Consolas", 9),
        )
        self.log_text.grid(row=5, column=0, sticky="ew")
        self.log_text.configure(state="disabled")

    # --------------------------------------------------------------- yardımcı
    def _action_button(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        color: str,
        hover: str,
    ) -> tk.Button:
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=color,
            fg="#07111f",
            activebackground=hover,
            activeforeground="#07111f",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            bd=0,
            padx=20,
            pady=12,
            cursor="hand2",
        )
        button.bind("<Enter>", lambda _e: button.configure(bg=hover))
        button.bind("<Leave>", lambda _e: button.configure(bg=color))
        self.action_buttons.append(button)
        return button

    def _secondary_button(
        self, parent: tk.Misc, text: str, command: Callable[[], None]
    ) -> tk.Button:
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=PANEL_2,
            fg=TEXT,
            activebackground=BORDER,
            activeforeground=TEXT,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=14,
            pady=9,
            cursor="hand2",
        )
        self.action_buttons.append(button)
        return button

    def _start_cpu_monitor(self) -> None:
        """CPU/RAM kullanımını her 2 saniyede bir günceller."""
        try:
            import psutil
            self._cpu_monitor_process = psutil.Process()
            self._cpu_monitor_running = True
            self._update_cpu_monitor()
        except ImportError:
            if hasattr(self, 'cpu_usage_label'):
                self.cpu_usage_label.config(text="CPU: psutil yok | RAM: ? MB")

    def _update_cpu_monitor(self) -> None:
        if not getattr(self, '_cpu_monitor_running', False):
            return
        try:
            import psutil
            cpu_pct = self._cpu_monitor_process.cpu_percent(interval=None)
            mem_mb = self._cpu_monitor_process.memory_info().rss / 1024 / 1024
            threads = self._cpu_monitor_process.num_threads()
            if hasattr(self, 'cpu_usage_label'):
                self.cpu_usage_label.config(
                    text=f"CPU: %{cpu_pct:.0f}  |  RAM: {mem_mb:.0f} MB  |  İş Parçacığı: {threads}"
                )
        except Exception:
            pass
        if getattr(self, '_cpu_monitor_running', False):
            self.after(2000, self._update_cpu_monitor)

    def _configure_tree_tags(self, tree: ttk.Treeview) -> None:
        tree.tag_configure("won", foreground=SOFT_GREEN)
        tree.tag_configure("lost", foreground=SOFT_RED)
        tree.tag_configure("pending", foreground=SOFT_YELLOW)
        tree.tag_configure("void", foreground=MUTED)

    def log(self, message: str) -> None:
        timestamp = today_local(self.config.app.timezone).isoformat()
        line = f"[{timestamp}] {message}\n"
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line)
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        except (AttributeError, tk.TclError):
            pass

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for button in self.action_buttons:
            try:
                button.configure(state=state)
            except tk.TclError:
                pass
        try:
            self.cancel_button.configure(state="normal" if busy else "disabled")
        except tk.TclError:
            pass
        if busy:
            self.status_var.set(message or "Çalışıyor...")
            self.progress.start(12)
        else:
            self.progress.stop()
            if message:
                self.status_var.set(message)

    def on_cancel(self) -> None:
        if not self.busy:
            return
        self.cancel_event.set()
        self.status_var.set("İptal istendi; güvenli noktada durdurulacak...")

    def _emit(self, text: str) -> None:
        """Worker thread'den arayuz durum satirina guvenli mesaj gonderir."""
        self.queue.put(("progress", text))

    def run_task(
        self,
        title: str,
        func: Callable[[], object],
        *,
        silent: bool = False,
    ) -> None:
        if self.busy:
            return
        self.cancel_event.clear()
        self._set_busy(True, title)

        def runner() -> None:
            try:
                result = func()
                if self.cancel_event.is_set():
                    self.queue.put(("cancelled", title))
                else:
                    self.queue.put(("ok", title, result, silent))
            except Cancelled:
                self.queue.put(("cancelled", title))
            except Exception as exc:  # noqa: BLE001 - kullanıcıya gösterilir
                self.queue.put(("error", title, str(exc), traceback.format_exc(), silent))

        threading.Thread(target=runner, daemon=True).start()
        self.after(120, self._poll_queue)

    def _set_banner(self, message: str = "", error: bool = False) -> None:
        self.banner_var.set(message)
        self.banner_label.configure(fg=SOFT_RED if error else SOFT_GREEN)
        if message:
            self.banner_label.grid()
        else:
            self.banner_label.grid_remove()

    def _poll_queue(self) -> None:
        while True:
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "progress":
                _, text = item
                self.status_var.set(text)
            elif kind == "ok":
                _, title, result, silent = item
                self._set_busy(False, title)
                self._set_banner("")
                self._handle_result(result, silent=silent)
            elif kind == "cancelled":
                _, title = item
                self._set_busy(False, "İptal edildi.")
                self._set_banner(f"{title}: kullanıcı iptal etti.", error=True)
                self.log(f"{title}: iptal edildi.")
            else:
                _, title, message, trace, silent = item
                self._set_busy(False, "Hata oluştu.")
                self._set_banner(f"HATA - {title}: {message}", error=True)
                self.logger.error("%s: %s\n%s", title, message, trace)
                self.log(f"HATA - {title}: {message}")
                if not silent:
                    messagebox.showerror("İşlem başarısız", message)
        if self.busy:
            self.after(150, self._poll_queue)

    def _handle_result(self, result: object, *, silent: bool = False) -> None:
        if isinstance(result, GenerateResult):
            self.log(result.message)
            if not silent:
                if result.coupon_id is not None:
                    messagebox.showinfo("Kupon oluşturuldu", result.message)
                else:
                    messagebox.showwarning("Kupon oluşturulamadı", result.message)
            self.refresh_all()
            return
        if isinstance(result, SettleSummary):
            summary = (
                f"{result.coupons_settled} kupon sonuçlandı, "
                f"{result.selections_settled} seçim işlendi "
                f"(tuttu {result.won}, yattı {result.lost}, iptal {result.void}, "
                f"bekleyen {result.pending})."
            )
            self.log(summary)
            self.refresh_all()
            if not silent:
                messagebox.showinfo("Sonuçlar güncellendi", summary)
            return
        if isinstance(result, dict):
            message = result.get("message", "Tamamlandı.")
            self.log(str(message))
            self.refresh_all()
            if not silent:
                messagebox.showinfo("Tamamlandı", str(message))
            return
        if isinstance(result, list):
            self._fill_matches(result)
            self.log(f"Maç listesi yüklendi: {len(result)} maç.")
            self.status_var.set(f"{len(result)} yaklaşan maç yüklendi.")
            return
        self.refresh_all()

    # ----------------------------------------------------------------- görevler
    def _open_connection(self) -> sqlite3.Connection:
        conn = connect(self.config.app.db_path)
        init_db(conn, self.config.bankroll.initial)
        return conn

    def _selected_mode(self) -> str:
        return {
            "Garanti": "garanti",
            "Dengeli": "dengeli",
            "Agresif": "agresif",
            "Nominal": "nominal",
            "Gol Kuponu": "gol_kuponu",
        }.get(self.mode_var.get(), "dengeli")

    def _effective_config(self) -> Config:
        tier2 = bool(self.tier2_var.get())
        cpu_workers = int(self.cpu_workers_var.get()) if hasattr(self, 'cpu_workers_var') else self.config.data.max_workers
        filters = replace(self.config.filters, tier2_enabled=tier2)
        data = replace(self.config.data, max_workers=cpu_workers)
        return replace(self.config, filters=filters, data=data)

    def _on_cpu_workers_change(self) -> None:
        if hasattr(self, 'cpu_label'):
            self.cpu_label.config(text=f"{self.cpu_workers_var.get()}/8 çekirdek")

    def _quick_settle(
        self, conn: sqlite3.Connection, config: Config, provider
    ) -> str:
        self._emit("Bekleyen sonuçlar kontrol ediliyor...")
        try:
            summary = settle_pending(
                conn, config, provider, self.logger, force_refresh=False
            )
        except DataError as exc:
            return f"(Sonuç kontrolü atlandı: {exc}) "
        if summary.selections_settled:
            return (
                f"{summary.selections_settled} seçim güncellendi "
                f"(tuttu {summary.won}, yattı {summary.lost}, iptal {summary.void}). "
            )
        return ""

    def _task_generate_daily(self) -> GenerateResult:
        config = self._effective_config()
        conn = self._open_connection()
        try:
            provider = FootballDataUkProvider(
                config, self.logger, cancel_event=self.cancel_event
            )
            settle_note = self._quick_settle(conn, config, provider)
            self._emit("Günlük kupon için maçlar hazırlanıyor...")
            result = generate_daily_coupon(
                conn,
                config,
                provider,
                self.logger,
                force_refresh=True,
                coupon_mode=self._selected_mode(),
            )
            if settle_note:
                result.message = f"{settle_note}{result.message}"
            return result
        finally:
            conn.close()

    def _task_generate_live(self) -> GenerateResult:
        config = self._effective_config()
        conn = self._open_connection()
        try:
            provider = FootballDataUkProvider(
                config, self.logger, cancel_event=self.cancel_event
            )
            settle_note = self._quick_settle(conn, config, provider)
            self._emit("Canlı maç kuponu hazırlanıyor...")
            result = generate_live_coupon(
                conn,
                config,
                provider,
                self.logger,
                force_refresh=True,
                live_window_minutes=config.live.strict_window_minutes,
                coupon_mode=self._selected_mode(),
            )
            if settle_note:
                result.message = f"{settle_note}{result.message}"
            return result
        finally:
            conn.close()

    def _task_settle(self) -> SettleSummary:
        config = self._effective_config()
        conn = self._open_connection()
        try:
            provider = FootballDataUkProvider(
                config, self.logger, cancel_event=self.cancel_event
            )
            return settle_pending(
                conn,
                config,
                provider,
                self.logger,
                force_refresh=True,
            )
        finally:
            conn.close()

    def _task_update_data(self) -> dict[str, object]:
        config = self._effective_config()
        conn = self._open_connection()
        try:
            provider = FootballDataUkProvider(
                config, self.logger, cancel_event=self.cancel_event
            )
            self._emit("Yaklaşan maçlar indiriliyor...")
            fixtures = provider.get_fixtures(force_refresh=True)
            seasons = recent_season_codes(
                today_local(config.app.timezone),
                config.data.history_seasons,
            )
            self._emit("Geçmiş sezon verileri indiriliyor...")
            records = provider.get_results(seasons, force_refresh=True)
            message = (
                f"Veriler güncellendi: {len(fixtures)} yaklaşan maç, "
                f"{len(records)} geçmiş maç."
            )
            return {"message": message}
        except DataError as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            conn.close()

    def _auto_settle(self, *, silent: bool = True) -> None:
        self.run_task(
            "Otomatik sonuç kontrolü yapılıyor...",
            self._task_settle,
            silent=silent,
        )

    def _auto_settle_tick(self) -> None:
        if not self.busy:
            self._auto_settle(silent=True)
        self.after(
            max(1, self.config.settlement.auto_settle_interval_minutes) * 60_000,
            self._auto_settle_tick,
        )

    def _manual_result(self, selection_id: int) -> None:
        conn = self._open_connection()
        try:
            row = conn.execute(
                "SELECT * FROM selections WHERE id = ?", (selection_id,)
            ).fetchone()
            if row is None:
                messagebox.showerror("Manuel sonuç", "Seçim bulunamadı.")
                return
            score_text = simpledialog.askstring(
                "Manuel sonuç",
                f"{row['home_team']} - {row['away_team']}\n"
                f"Piyasa: {MARKET_LABELS.get(str(row['market']), row['market'])}\n"
                "Maç sonucu (ör. 2-1):",
                parent=self,
            )
            if not score_text:
                return
            try:
                home_text, away_text = score_text.replace(":", "-").split("-", 1)
                home_goals, away_goals = int(home_text.strip()), int(away_text.strip())
                if home_goals < 0 or away_goals < 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Manuel sonuç", "Skor '2-1' biçiminde olmalı.")
                return

            home_ht = away_ht = None
            if str(row["market"]) in {
                "HT_O05",
                "HT_U05",
                "HT_O15",
                "HT_U15",
                "SH_O05",
                "SH_U05",
                "SH_O15",
                "SH_U15",
                "BOTH_O15",
                "BOTH_U15",
                "H_BOTH_SCORE",
                "A_BOTH_SCORE",
            } or str(row["market"]).startswith("HTFT_"):
                ht_text = simpledialog.askstring(
                    "Manuel sonuç",
                    "İlk yarı sonucu (ör. 1-0):",
                    parent=self,
                )
                if not ht_text:
                    return
                try:
                    ht_home_text, ht_away_text = ht_text.replace(":", "-").split("-", 1)
                    home_ht, away_ht = int(ht_home_text.strip()), int(ht_away_text.strip())
                    if home_ht < 0 or away_ht < 0 or home_ht > home_goals or away_ht > away_goals:
                        raise ValueError
                except ValueError:
                    messagebox.showerror(
                        "Manuel sonuç",
                        "İlk yarı skoru geçerli ve maç sonucundan büyük olmamalı.",
                    )
                    return

            try:
                won = market_won(
                    str(row["market"]),
                    home_goals,
                    away_goals,
                    home_ht,
                    away_ht,
                )
            except ValueError as exc:
                messagebox.showerror("Manuel sonuç", str(exc))
                return
            if won is None:
                messagebox.showerror(
                    "Manuel sonuç",
                    "Bu piyasa için sonuç hesaplanamadı; gerekli skor eksik.",
                )
                return

            actual = f"{home_goals}-{away_goals}"
            if home_ht is not None and away_ht is not None:
                actual += f" (IY {home_ht}-{away_ht})"
            update_selection_result(
                conn,
                selection_id,
                status="won" if won else "lost",
                actual_score=actual,
                settled_at=iso_now(self.config.app.timezone),
                result_note="Manuel sonuç",
            )
            message = finalize_coupon(
                conn,
                int(row["coupon_id"]),
                iso_now(self.config.app.timezone),
            )
            if message:
                self.log(message)
            self.refresh_all()
            messagebox.showinfo(
                "Manuel sonuç",
                message or "Seçim güncellendi; kuponun diğer bacakları bekliyor.",
            )
        finally:
            conn.close()

    def _task_load_matches(self) -> list[dict]:
        """Maçları görüntüle: sadece SQLite'dan okur, ağ/indirme yapmaz."""
        config = self._effective_config()
        conn = self._open_connection()
        try:
            today = today_local(config.app.timezone)
            end = today + timedelta(days=1)
            frame = upcoming_matches_from_predictions(conn, today, end)
        finally:
            conn.close()

        if frame.empty:
            self._emit("Görüntülemek için kayıtlı tahmin yok. Önce 'Kupon Yap' çalıştırın.")
            return []

        rows: list[dict] = []
        tier1 = set(config.filters.tier1_leagues)
        for _, row in frame.iterrows():
            league = str(row["league"])
            priced = all(
                row.get(col) is not None
                for col in ("ms1_odds", "msx_odds", "ms2_odds")
            )
            big = "★" if league in tier1 and priced else ""
            rows.append(
                {
                    "fixture": None,
                    "prediction": None,
                    "league": league,
                    "league_name": str(row["market_label"]),
                    "date": row["match_date"],
                    "time": row["kickoff_time"] or "-",
                    "home": str(row["home_team"]),
                    "away": str(row["away_team"]),
                    "ms1": row.get("ms1_odds"),
                    "msx": row.get("msx_odds"),
                    "ms2": row.get("ms2_odds"),
                    "o25": row.get("o25_odds"),
                    "u25": row.get("u25_odds"),
                    "big": big,
                    "db_row": row,
                }
            )
        return rows

    def _fill_matches(self, rows) -> None:
        self.matches_data = list(rows)
        self._render_matches()

    def _render_matches(self) -> None:
        for item in self.matches_tree.get_children():
            self.matches_tree.delete(item)
        selected = self.league_filter_var.get()
        tier1 = set(self.config.filters.tier1_leagues)
        for idx, data in enumerate(self.matches_data):
            if selected != "Tümü" and data["league_name"] != selected:
                continue
            league = data["league"]
            priced = all(data.get(k) is not None for k in ("ms1", "msx", "ms2"))
            big = "★" if league in tier1 and priced else ""
            self.matches_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    big,
                    data["league_name"],
                    data["date"].isoformat() if hasattr(data["date"], "isoformat") else str(data["date"]),
                    data["time"],
                    f"{data['home']} - {data['away']}",
                    fmt_odds(data.get("ms1")),
                    fmt_odds(data.get("msx")),
                    fmt_odds(data.get("ms2")),
                    fmt_odds(data.get("o25")),
                    fmt_odds(data.get("u25")),
                ),
            )

    def on_match_detail(self) -> None:
        selection = self.matches_tree.selection()
        if not selection:
            messagebox.showinfo("Maç detayı", "Önce listeden bir maç seçin.")
            return
        try:
            index = int(selection[0])
        except ValueError:
            return
        if 0 <= index < len(self.matches_data):
            self._open_match_detail(self.matches_data[index])

    def _open_match_detail(self, data: dict) -> None:
        db_row = data.get("db_row")
        if db_row is None:
            messagebox.showinfo("Maç detayı", "Bu maç için veritabanı kaydı bulunamadı.")
            return
        match_date = str(db_row["match_date"])
        league = str(db_row["league"])
        home = str(db_row["home_team"])
        away = str(db_row["away_team"])

        conn = self._open_connection()
        try:
            rows = match_predictions_from_db(conn, match_date, league, home, away)
        finally:
            conn.close()

        if not rows:
            messagebox.showinfo("Maç detayı", "Bu maç için tahmin kaydı bulunamadı.")
            return

        row0 = rows[0]
        win = tk.Toplevel(self)
        win.title(f"{home} - {away}")
        win.configure(bg=BG)
        win.geometry("900x620")
        win.transient(self)

        header = tk.Frame(win, bg=BG)
        header.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(
            header,
            text=f"{home} - {away}",
            font=("Segoe UI", 13, "bold"),
            fg=TEXT,
            bg=BG,
        ).pack(anchor="w")
        tk.Label(
            header,
            text=(
                f"{db_row['market_label']} · {match_date} "
                f"{db_row['kickoff_time'] or ''}"
            ),
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
        ).pack(anchor="w")
        reliable = bool(row0["reliable"])
        reliability = "Güvenilir" if reliable else "Düşük güven"
        tk.Label(
            header,
            text=f"Model: {reliability} · {row0['reliability_note'] or ''}",
            font=("Segoe UI", 9),
            fg=MUTED,
            bg=BG,
        ).pack(anchor="w")

        tree_frame = tk.Frame(win, bg=BG)
        tree_frame.pack(fill="both", expand=True, padx=16, pady=(4, 0))
        columns = ("market", "model", "real", "est", "source")
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=15)
        headings = {
            "market": ("Piyasa", 320),
            "model": ("Model %", 90),
            "real": ("Gerçek Oran", 100),
            "est": ("Tahmini Oran", 110),
            "source": ("Kaynak", 100),
        }
        for key, (label, width) in headings.items():
            tree.heading(key, text=label)
            tree.column(
                key,
                width=width,
                anchor="w" if key == "market" else "center",
            )
        from kupon.odds import estimate_odds
        from kupon.engine.ratings import Prediction

        for prow in rows:
            market = str(prow["market"])
            probability = float(prow["model_prob"]) if prow["model_prob"] is not None else None
            real = float(prow["odds"]) if prow["odds"] is not None else None
            estimated = None
            if real is None and probability is not None and 0.0 < probability < 1.0:
                # Minimal Prediction-like object for estimate_odds
                class _P:
                    probs = {market: probability}
                estimated = estimate_odds(_P(), market, self.config.odds)
            if real is not None:
                source = "Gerçek"
            elif estimated is not None:
                source = "Tahmini"
            else:
                source = "-"
            tree.insert(
                "",
                "end",
                iid=market,
                values=(
                    MARKET_LABELS.get(market, market),
                    fmt_pct(probability) if probability is not None else "-",
                    fmt_odds(real),
                    fmt_odds(estimated),
                    source,
                ),
            )
        tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")

        form = tk.Frame(win, bg=BG)
        form.pack(fill="x", padx=16, pady=(10, 14))
        tk.Label(
            form, text="Piyasa:", font=("Segoe UI", 9), fg=MUTED, bg=BG
        ).pack(side="left")
        market_var = tk.StringVar()
        odds_var = tk.StringVar()
        market_box = ttk.Combobox(
            form,
            textvariable=market_var,
            values=list(ALL_MARKETS),
            state="readonly",
            width=20,
        )
        market_box.pack(side="left", padx=(4, 12))
        tk.Label(
            form, text="Oran:", font=("Segoe UI", 9), fg=MUTED, bg=BG
        ).pack(side="left")
        odds_entry = tk.Entry(
            form,
            textvariable=odds_var,
            width=10,
            bg=PANEL_2,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
        )
        odds_entry.pack(side="left", padx=(4, 12))

        def on_select(_event=None) -> None:
            market = market_var.get()
            if not market:
                return
            for prow in rows:
                if str(prow["market"]) == market:
                    real = prow["odds"]
                    if real is not None:
                        odds_var.set(f"{float(real):.2f}")
                    else:
                        prob = prow["model_prob"]
                        estimated = None
                        if prob is not None and 0.0 < float(prob) < 1.0:
                            class _P:
                                probs = {market: float(prob)}
                            estimated = estimate_odds(_P(), market, self.config.odds)
                        odds_var.set(f"{estimated:.2f}" if estimated is not None else "")
                    break

        market_box.bind("<<ComboboxSelected>>", on_select)

        def add_leg() -> None:
            market = market_var.get()
            if not market:
                messagebox.showinfo("Manuel oran", "Bir piyasa seçin.", parent=win)
                return
            try:
                odds = float(odds_var.get().strip().replace(",", "."))
            except ValueError:
                messagebox.showerror(
                    "Manuel oran", "Geçerli bir oran girin.", parent=win
                )
                return
            if odds <= 1.0:
                messagebox.showerror(
                    "Manuel oran", "Oran 1.00'den büyük olmalı.", parent=win
                )
                return
            key = match_key(
                date.fromisoformat(match_date), league, home, away
            )
            for leg in self.manual_legs:
                if leg["match_key"] == key and leg["market"] == market:
                    messagebox.showinfo(
                        "Manuel kupon",
                        "Bu maç/piyasa zaten sepette.",
                        parent=win,
                    )
                    return
            prob = None
            for prow in rows:
                if str(prow["market"]) == market:
                    prob = float(prow["model_prob"]) if prow["model_prob"] is not None else None
                    break
            real = None
            for prow in rows:
                if str(prow["market"]) == market:
                    real = float(prow["odds"]) if prow["odds"] is not None else None
                    break
            estimated = None
            if real is None and prob is not None and 0.0 < prob < 1.0:
                class _P:
                    probs = {market: prob}
                estimated = estimate_odds(_P(), market, self.config.odds)
            if real is not None and abs(odds - real) < 1e-9:
                source = "gercek"
            elif estimated is not None and abs(odds - estimated) < 1e-9:
                source = "tahmini"
            else:
                source = "manuel"
            self.manual_legs.append(
                {
                    "match_key": key,
                    "fixture": None,
                    "market": market,
                    "odds": odds,
                    "odds_source": source,
                    "model_prob": prob,
                    "edge": (prob * odds - 1.0) if prob is not None and source != "tahmini" else None,
                }
            )
            self._fill_manual_basket()
            messagebox.showinfo(
                "Manuel kupon", "Seçim sepete eklendi.", parent=win
            )

        add_button = self._secondary_button(form, "Sepete Ekle", add_leg)
        add_button.pack(side="left", padx=(4, 0))
        close_button = self._secondary_button(form, "Kapat", win.destroy)
        close_button.pack(side="right")

        for preferred in ("MS1", "MS2", "KG", "O25"):
            if any(str(prow["market"]) == preferred for prow in rows):
                market_var.set(preferred)
                break
        on_select()

    def _append_manual_leg(
        self, data: dict, market: str, odds: float, odds_source: str
    ) -> bool:
        fixture = data["fixture"]
        prediction = data["prediction"]
        key = match_key(fixture.date, fixture.league, fixture.home, fixture.away)
        for leg in self.manual_legs:
            if leg["match_key"] == key and leg["market"] == market:
                return False
        probability = prediction.probs.get(market)
        edge = (
            probability * odds - 1.0
            if probability is not None and odds_source != "tahmini"
            else None
        )
        self.manual_legs.append(
            {
                "match_key": key,
                "fixture": fixture,
                "market": market,
                "odds": odds,
                "odds_source": odds_source,
                "model_prob": probability,
                "edge": edge,
            }
        )
        self._fill_manual_basket()
        return True

    def _fill_manual_basket(self) -> None:
        for item in self.manual_tree.get_children():
            self.manual_tree.delete(item)
        labels = {
            "gercek": "Gerçek",
            "tahmini": "Tahmini",
            "manuel": "Manuel",
        }
        total = 1.0
        for index, leg in enumerate(self.manual_legs):
            fixture = leg["fixture"]
            total *= float(leg["odds"])
            self.manual_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    f"{fixture.home} - {fixture.away}",
                    MARKET_LABELS.get(leg["market"], leg["market"]),
                    f"{float(leg['odds']):.2f}",
                    labels.get(leg["odds_source"], leg["odds_source"]),
                ),
            )
        if self.manual_legs:
            self.manual_total_label.configure(
                text=(
                    f"{len(self.manual_legs)} seçim · toplam oran {total:.2f}"
                ),
                fg=TEXT,
            )
        else:
            self.manual_total_label.configure(text="Sepet boş.", fg=MUTED)

    def on_remove_manual_leg(self) -> None:
        selection = self.manual_tree.selection()
        if not selection:
            return
        try:
            index = int(selection[0])
        except ValueError:
            return
        if 0 <= index < len(self.manual_legs):
            self.manual_legs.pop(index)
            self._fill_manual_basket()

    def on_save_manual_coupon(self) -> None:
        if not self.manual_legs:
            messagebox.showinfo("Manuel kupon", "Sepet boş.")
            return
        conn = self._open_connection()
        try:
            bankroll = get_current_bankroll(conn)
            default_stake = round(bankroll * self.config.bankroll.stake_pct, 2)
            default_stake = max(self.config.bankroll.min_stake, default_stake)
            default_stake = min(default_stake, bankroll)
            text = simpledialog.askstring(
                "Manuel kupon",
                f"Bahis tutarı (kasa {fmt_money(bankroll)}):",
                initialvalue=f"{default_stake:.2f}",
                parent=self,
            )
            if text is None:
                return
            try:
                stake = float(text.replace(",", "."))
            except ValueError:
                messagebox.showerror("Manuel kupon", "Geçerli bir tutar girin.")
                return
            if stake <= 0:
                messagebox.showerror("Manuel kupon", "Tutar pozitif olmalı.")
                return

            total_odds = 1.0
            selections = []
            for leg in self.manual_legs:
                fixture = leg["fixture"]
                total_odds *= float(leg["odds"])
                selections.append(
                    {
                        "match_date": fixture.date.isoformat(),
                        "kickoff_time": fixture.time,
                        "league": fixture.league,
                        "league_name": league_name(fixture.league),
                        "home_team": fixture.home,
                        "away_team": fixture.away,
                        "market": leg["market"],
                        "odds": float(leg["odds"]),
                        "odds_source": leg["odds_source"],
                        "model_prob": leg["model_prob"],
                        "edge": leg["edge"],
                        "reason": "Manuel kupon (Maçlar sekmesi)",
                    }
                )
            coupon_id, _ = insert_coupon(
                conn,
                created_at=iso_now(self.config.app.timezone),
                coupon_date=today_local(self.config.app.timezone).isoformat(),
                type_="manual",
                stake=stake,
                odds_snapshot=round(total_odds, 4),
                selections=selections,
                note="Maçlar sekmesinden manuel oluşturuldu",
                source="manual",
                mode=self._selected_mode(),
            )
            self.manual_legs.clear()
            self._fill_manual_basket()
            self.refresh_all()
            messagebox.showinfo(
                "Manuel kupon", f"Manuel kupon #{coupon_id} kaydedildi."
            )
        except ValueError as exc:
            messagebox.showerror("Manuel kupon", str(exc))
        finally:
            conn.close()

    # ---------------------------------------------------------------- eylemler
    def on_load_matches(self) -> None:
        self.run_task("Maç listesi yükleniyor...", self._task_load_matches)

    def on_generate_daily(self) -> None:
        self.run_task(
            "Günlük kupon hazırlanıyor (maçlar, model ve oranlar kontrol ediliyor)...",
            self._task_generate_daily,
        )

    def on_generate_live(self) -> None:
        self.run_task(
            "Canlı maçlar taranıyor ve kupon hazırlanıyor...",
            self._task_generate_live,
        )

    def on_settle(self) -> None:
        self.run_task("Sonuçlar indiriliyor ve kuponlar sonuçlandırılıyor...", self._task_settle)

    def on_update_data(self) -> None:
        self.run_task("Ücretsiz CSV verileri güncelleniyor...", self._task_update_data)

    def on_open_folder(self) -> None:
        try:
            os.startfile(str(PROJECT_ROOT))  # type: ignore[attr-defined]
        except OSError as exc:
            messagebox.showerror("Klasör açılamadı", str(exc))

    # ------------------------------------------------------------------ yenile
    def refresh_all(self) -> None:
        try:
            conn = self._open_connection()
            try:
                bankroll = get_current_bankroll(conn)
                coupons = coupons_df(conn)
                stats = dashboard_stats(conn)
                events = events_df(conn, limit=50)
                generate_event = last_event(conn, "generate")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            self.log(f"Veritabanı okunamadı: {exc}")
            return

        self.bankroll_label.configure(text=fmt_money(bankroll))
        self.home_cards["bankroll"].configure(text=fmt_money(bankroll))
        self.stats_cards["bankroll"].configure(text=fmt_money(bankroll))
        self.date_label.configure(
            text=f"Bugün: {today_local(self.config.app.timezone).isoformat()}"
        )
        self.home_coupons = coupons
        self.archive_coupons = coupons
        self._fill_home(stats, generate_event)
        self._fill_archive()
        self._fill_stats(stats)
        self._fill_events(events)
        self._fill_system(stats)

    def _fill_home(self, stats: dict, generate_event: sqlite3.Row | None) -> None:
        today = today_local(self.config.app.timezone).isoformat()
        for item in self.home_tree.get_children():
            self.home_tree.delete(item)
        rows = []
        if self.home_coupons is not None and not self.home_coupons.empty:
            rows = self.home_coupons[self.home_coupons["coupon_date"] == today].to_dict("records")
        for row in rows:
            self.home_tree.insert(
                "",
                "end",
                iid=str(int(row["id"])),
                values=(
                    int(row["id"]),
                    row["coupon_date"],
                    row["source_label"],
                    int(row["leg_count"]),
                    fmt_odds(row["odds_snapshot"]),
                    fmt_money(row["stake"]),
                    row["status_label"],
                ),
                tags=(status_tag(str(row["status"])),),
            )
        if rows:
            first = self.home_tree.get_children()[0]
            self.home_tree.selection_set(first)
            self.home_tree.focus(first)
            self._load_detail(self.home_detail, int(rows[0]["id"]))
        else:
            self.home_detail.clear()

        today_count = len(rows)
        status_text = "Yok"
        if rows:
            labels = [str(row["status_label"]) for row in rows]
            status_text = f"{today_count} kupon"
            if "Beklemede" in labels:
                status_text += " (bekliyor)"
        self.home_cards["today"].configure(text=status_text)
        self.home_cards["total"].configure(text=str(stats["total_coupons"]))
        self.home_cards["hit"].configure(text=fmt_pct(stats["coupon_hit_pct"]))
        if generate_event is not None:
            self.status_var.set(f"Son işlem: {generate_event['ts'][:16]} - {generate_event['message'][:90]}")

    def _fill_archive(self) -> None:
        for item in self.archive_tree.get_children():
            self.archive_tree.delete(item)
        self.archive_map.clear()
        if self.archive_coupons is None or self.archive_coupons.empty:
            self.archive_detail.clear()
            for key, value in {
                "total": "0",
                "won": "0",
                "lost": "0",
                "pending": "0",
                "void": "0",
                "hit": "%0.0",
            }.items():
                self.archive_cards[key].configure(text=value)
            return

        source_filter = self.source_filter.get()
        status_filter = self.status_filter.get()
        frame = self.archive_coupons.copy()
        if source_filter != "Tümü":
            frame = frame[frame["source_label"] == source_filter]
        if status_filter != "Tümü":
            frame = frame[frame["status_label"] == status_filter]

        for row in frame.to_dict("records"):
            profit = row["profit"]
            profit_text = "-" if profit is None or profit != profit else fmt_money(profit)
            payout_text = (
                "-"
                if row["payout"] is None or row["payout"] != row["payout"]
                else fmt_money(row["payout"])
            )
            item = self.archive_tree.insert(
                "",
                "end",
                iid=str(int(row["id"])),
                values=(
                    int(row["id"]),
                    row["coupon_date"],
                    row["source_label"],
                    int(row["leg_count"]),
                    fmt_odds(row["odds_snapshot"]),
                    fmt_money(row["stake"]),
                    payout_text,
                    profit_text,
                    row["status_label"],
                ),
                tags=(status_tag(str(row["status"])),),
            )
            self.archive_map[int(row["id"])] = row
        if self.archive_tree.get_children():
            first = self.archive_tree.get_children()[0]
            self.archive_tree.selection_set(first)
            self.archive_tree.focus(first)
            self._load_detail(self.archive_detail, int(first))
        else:
            self.archive_detail.clear()

        all_coupons = self.archive_coupons
        total = len(all_coupons)
        won = int((all_coupons["status"] == "won").sum())
        lost = int((all_coupons["status"] == "lost").sum())
        pending = int((all_coupons["status"] == "pending").sum())
        void = int((all_coupons["status"] == "void").sum())
        hit = 100.0 * won / (won + lost) if (won + lost) else 0.0
        for key, value in {
            "total": str(total),
            "won": str(won),
            "lost": str(lost),
            "pending": str(pending),
            "void": str(void),
            "hit": fmt_pct(hit),
        }.items():
            self.archive_cards[key].configure(text=value)

    def _fill_stats(self, stats: dict) -> None:
        self.stats_cards["bankroll"].configure(text=fmt_money(stats["current_bankroll"]))
        self.stats_cards["profit"].configure(text=fmt_money(stats["profit"]))
        self.stats_cards["roi"].configure(text=fmt_pct(stats["roi_pct"]))
        self.stats_cards["coupon_hit"].configure(text=fmt_pct(stats["coupon_hit_pct"]))
        self.stats_cards["selection_hit"].configure(text=fmt_pct(stats["selection_hit_pct"]))
        self.stats_cards["drawdown"].configure(text=fmt_money(stats["max_drawdown"]))

        for item in self.market_tree.get_children():
            self.market_tree.delete(item)
        breakdown = stats["market_breakdown"]
        for row in breakdown.to_dict("records"):
            self.market_tree.insert(
                "",
                "end",
                values=(
                    row["market_label"],
                    int(row["won"]),
                    int(row["lost"]),
                    int(row["pending"]),
                    int(row["void"]),
                    fmt_pct(row["hit_pct"]),
                ),
            )
        self.stats_note.configure(
            text=(
                f"Toplam yatırılan {fmt_money(stats['total_staked'])} | "
                f"toplam ödeme {fmt_money(stats['total_payout'])} | "
                f"bekleyen bahis {fmt_money(stats['pending_stake'])} | "
                f"en uzun kazanma serisi {stats['longest_win_streak']} | "
                f"en uzun kaybetme serisi {stats['longest_loss_streak']}. "
                "ROI yalnızca sonuçlanmış kuponlar üzerinden hesaplanır."
            )
        )

        # Sonuçlar doldur
        conn = self._open_connection()
        try:
            result_df = results_df(conn)
            hit7 = hit_summary(conn, 7)
            hit30 = hit_summary(conn, 30)
        finally:
            conn.close()

        for item in self.result_tree.get_children():
            self.result_tree.delete(item)
        if not result_df.empty:
            for _, row in result_df.iterrows():
                self.result_tree.insert(
                    "",
                    "end",
                    values=(
                        str(row["match_date"]),
                        f"{row['home_team']} - {row['away_team']}",
                        MARKET_LABELS.get(str(row["market"]), str(row["market"])),
                        str(row["model_pct"]),
                        str(row["actual_score"]),
                        str(row["result_label"]),
                        str(row["o25_label"]),
                    ),
                )

        self.hit_7_label.configure(
            text=f"Son 7 gün: {hit7['n']} tahmin | 1X2: {hit7['hit_1x2']} | 2.5: {hit7['hit_o25']}"
        )
        self.hit_30_label.configure(
            text=f"Son 30 gün: {hit30['n']} tahmin | 1X2: {hit30['hit_1x2']} | 2.5: {hit30['hit_o25']}"
        )

    def _fill_events(self, events) -> None:
        for item in self.events_tree.get_children():
            self.events_tree.delete(item)
        if events is None or events.empty:
            return
        for row in events.to_dict("records"):
            self.events_tree.insert(
                "",
                "end",
                values=(
                    str(row["ts"])[:19],
                    row["level"],
                    row["action"],
                    row["message"],
                ),
            )

    def _fill_system(self, stats: dict) -> None:
        active = [code for code in LEAGUE_NAMES if code in self.config.data.leagues]
        active_features = [code for code in FEATURED_LEAGUES if code in active]
        inactive_features = [code for code in FEATURED_LEAGUES if code not in active]
        lines = [
            "VERİ KAYNAĞI",
            "football-data.co.uk ücretsiz CSV dosyaları (API anahtarı, abonelik ve kota yok).",
            "",
            "AKTİF LİGLER (fikstür + oran + geçmiş sonuç)",
            ", ".join(f"{code} {LEAGUE_NAMES[code]}" for code in active_features),
            "",
            "KAPSAM DIŞI / VERİ BEKLEYEN LİGLER",
            (
                ", ".join(
                    f"{code} {LEAGUE_NAMES.get(code, code)}"
                    for code in inactive_features
                )
                if inactive_features
                else "Yok"
            ),
            (
                "Not: football-data.co.uk ücretsiz ana lig dosyalarında Brezilya, "
                "Arjantin ve Suudi Arabistan fikstür/oran verisi bulunmuyor. "
                "Brezilya ve Arjantin için ücretsiz fikstür kaynağı bağlanana kadar "
                "bu ligler otomatik kupona giremez; Suudi Arabistan verisi kaynakta yok."
            ),
            "",
            f"Veritabanı: {self.config.app.db_path}",
            f"Cache: {self.config.app.cache_dir}",
            f"Log: {self.config.app.log_dir}",
            f"Saat dilimi: {self.config.app.timezone}",
            (
                f"Filtreler: min oran {self.config.filters.min_odds:.2f}, "
                f"min value {self.config.filters.min_value:.2f}, "
                f"maç başı max oran {self.config.filters.max_leg_odds:.2f}, "
                f"hedef kupon oranı {self.config.filters.max_total_odds:.2f}, "
                f"sert üst sınır {self.config.filters.hard_max_total_odds:.2f}, "
                f"kupon {self.config.filters.min_legs}-{self.config.filters.max_legs} maç"
            ),
            (
                f"Kasa: başlangıç {fmt_money(self.config.bankroll.initial)}, "
                f"bahis oranı %{self.config.bankroll.stake_pct * 100:.1f}, "
                f"canlı penceresi {self.config.live.strict_window_minutes} dk, "
                f"oto-settle {self.config.settlement.auto_settle_interval_minutes} dk"
            ),
            (
                "Oranlar: gerçek oranlar football-data.co.uk; diğer piyasalar modelden "
                "tahmini oran. Tahmini oranlar otomatik kupona girmez."
            ),
            f"Toplam kupon: {stats['total_coupons']} | kazanan: {stats['won_coupons']} | "
            f"kaybeden: {stats['lost_coupons']} | bekleyen: {stats['pending_coupons']}",
            "",
            "GÜVENLİK",
            "Bu uygulama yalnızca sanal/paper trading yapar. Gerçek bahis oynamaz, "
            "para yatırmaz, bahis hesabına bağlanmaz. Model çıktıları kesin değildir.",
        ]
        self.system_text.configure(state="normal")
        self.system_text.delete("1.0", "end")
        self.system_text.insert("1.0", "\n".join(lines))
        self.system_text.configure(state="disabled")

    # ----------------------------------------------------------------- detaylar
    def _load_detail(self, panel: DetailPanel, coupon_id: int) -> None:
        conn = self._open_connection()
        try:
            coupon, legs = get_coupon_details(conn, coupon_id)
        finally:
            conn.close()
        if coupon is None:
            panel.clear()
            return
        panel.show(coupon, legs)

    def _on_home_select(self, _event=None) -> None:
        selection = self.home_tree.selection()
        if selection:
            self._load_detail(self.home_detail, int(selection[0]))

    def _on_archive_select(self, _event=None) -> None:
        selection = self.archive_tree.selection()
        if selection:
            self._load_detail(self.archive_detail, int(selection[0]))


def run_selftest() -> int:
    """Self-test for the executable. Returns 0 on success, 1 on failure."""
    import logging
    import traceback
    from pathlib import Path
    
    log_path = Path(sys.executable).parent / "logs" / "selftest.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler()
        ]
    )
    logger = logging.getLogger("selftest")
    
    def log_ok(msg):
        logger.info(f"OK: {msg}")
    
    def log_fail(msg, exc=None):
        logger.error(f"FAIL: {msg}")
        if exc:
            logger.error(traceback.format_exc())
    
    try:
        # 1. kupon.* modüllerini import et
        import kupon.config
        import kupon.db
        import kupon.engine.predictor
        import kupon.generate
        import kupon.settlement
        import kupon.stats
        import kupon.utils
        import kupon.leagues
        import kupon.markets
        import kupon.odds
        import kupon.data.football_data_uk
        import kupon.data.base
        import kupon.data.cache
        import kupon.calibration
        import kupon.strategy.coupon
        import kupon.strategy.bankroll
        import kupon.strategy.filters
        import kupon.engine.ratings
        import kupon.logging_setup
        log_ok("kupon.* modülleri import edildi")
    except Exception as e:
        log_fail("kupon modül import hatası", e)
        return 1
    
    try:
        # 2. load_config() çalışsın, config.toml bulunsun
        config = kupon.config.load_config()
        log_ok(f"config.toml yüklendi: {config.app.db_path}")
    except Exception as e:
        log_fail("config yükleme hatası", e)
        return 1
    
    try:
        # 3. zoneinfo.ZoneInfo("Europe/Istanbul") yüklensin
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Istanbul")
        log_ok(f"ZoneInfo yüklendi: {tz}")
    except Exception as e:
        log_fail("ZoneInfo yükleme hatası", e)
        return 1
    
    try:
        # 4. SQLite DB açılıp init_db çalışsın
        conn = kupon.db.connect(config.app.db_path)
        kupon.db.init_db(conn, config.bankroll.initial)
        conn.close()
        log_ok("SQLite DB init başarılı")
    except Exception as e:
        log_fail("DB init hatası", e)
        return 1
    
    try:
        # 5. Logger yazabilsin
        logger.info("Logger test mesajı")
        log_ok("Logger yazabiliyor")
    except Exception as e:
        log_fail("Logger yazma hatası", e)
        return 1
    
    logger.info("=== SELFTEST TAMAM: TÜM TESTLER GEÇTİ ===")
    return 0


def main() -> None:
    import traceback
    from pathlib import Path
    
    log_dir = Path(sys.executable).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    crash_log = log_dir / "crash.log"
    
    try:
        app = KuponApp()
        app.mainloop()
    except Exception as e:
        tb = traceback.format_exc()
        crash_log.write_text(tb, encoding="utf-8")
        try:
            from tkinter import messagebox
            messagebox.showerror(
                "Kupon Bot - Hata",
                f"Beklenmeyen hata oluştu.\nAyrıntı: {crash_log}\n\nHata: {e}"
            )
        except Exception:
            pass
        raise


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true", help="Run self-test and exit")
    args = parser.parse_args()
    if args.selftest:
        import sys
        sys.exit(run_selftest())
    main()
