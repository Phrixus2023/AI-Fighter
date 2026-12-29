"""AI 擂台 & 卡带机台 UI（左右分栏）。

左栏「AI 擂台」：卡带插槽（自由插卡/切换游戏）→ 1P/2P 玩家配置（AI / CPU / 真人）→ 开始实时对战 / 擂台日志。
右栏「排名」：Elo 排行榜（已移除单独报名表单/报名列表；AI 身份自动来自左侧配置与接口识别，用到的模型自动登记，唯一内置 KOF97FBBot 常驻）。

入口：
  - 双击项目根目录 `打开AI擂台.bat`
  - 或在街机窗口右上角点「AI 擂台」
  - 或 .venv\\Scripts\\python.exe scripts\\arena_ui.py
"""
from __future__ import annotations

import math
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_fighter.arena import (  # noqa: E402
    ARENA_DIR, Leaderboard, _load_json, _save_json, builtin_model_id, canonical_builtin_record,
    canonical_http_record, identify_http, model_status,
)
from ai_fighter.cartridge import (  # noqa: E402
    active_cartridge, add_rom_file, list_cartridges, remove_cartridge, set_active,
)
from ai_fighter.window_chrome import (  # noqa: E402
    enable_drag, finalize_borderless, hwnd_of, make_borderless, minimize_window,
    round_window_corners,
)

REGISTRY_PATH = ARENA_DIR / "contestants.json"

UI_STATUS = {"verified": "已核验", "mismatch": "声明≠接口", "declared_only": "仅声明", "builtin": "内置规则"}
MODE_KEY = {"AI": "ai", "CPU": "cpu", "真人": "human"}
KIND_LABEL = {"builtin": "内置规则AI（本地）", "http": "HTTP · OpenAI 兼容接口"}
KIND_LABEL_REV = {v: k for k, v in KIND_LABEL.items()}
BUILTIN_DESC = {
    "adaptive": "内置规则 AI · 自适应打法：自己选队，按战局切换稳健/压制/游斗（非大模型）",
}

# ---- 配色（与街机窗口同一套）
BG = "#08080f"
PANEL = "#111827"
PANEL2 = "#0e1626"
BD = "#2b3a55"
TXT = "#dbe7ff"
DIM = "#7f8ea8"
NEON = "#22e3ff"
GOLD = "#ffe066"
ORANGE = "#ff9f43"
GREEN = "#5ce69a"
RED = "#ff7b7b"
PURPLE = "#8b5cf6"

UI_W, UI_H = 1480, 900
SIDE_W = 378          # 左右两栏宽度：中间留出 680px 给独立街机窗口居中停靠
CENTER_W = 680
WINDOW_RADIUS = 16    # 主窗口外轮廓圆角
PANEL_RADIUS = 10     # 左/右大面板圆角
CARD_RADIUS = 8       # 面板内小卡片圆角


def _round_points(x0: float, y0: float, x1: float, y1: float, r: float, steps: int = 6):
    """圆角矩形轮廓采样点（Canvas 没有原生圆角矩形，用多段圆弧近似）。"""
    r = max(0.0, min(float(r), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    if r <= 0:
        return [x0, y0, x1, y0, x1, y1, x0, y1]
    pts = []
    corners = (
        (x1 - r, y0 + r, -90, 0),
        (x1 - r, y1 - r, 0, 90),
        (x0 + r, y1 - r, 90, 180),
        (x0 + r, y0 + r, 180, 270),
    )
    for cx, cy, a0, a1 in corners:
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


class RoundedPanel:
    """Canvas 打底 + 内部 Frame 的圆角面板；高度随内容自适应，或作为可伸展面板使用。"""

    def __init__(self, parent, bg=PANEL, border=BD, outer_bg=BG, radius=PANEL_RADIUS,
                 auto_height=True, height=120, inset=None):
        self._bg = bg
        self._border = border
        self._radius = radius
        self._auto_height = auto_height
        self._inset = max(3, radius // 2) if inset is None else inset
        self.outer = tk.Canvas(parent, bg=outer_bg, highlightthickness=0, bd=0, height=height)
        self.body = tk.Frame(self.outer, bg=bg)
        self._win = self.outer.create_window(self._inset, self._inset, anchor="nw", window=self.body)
        self._closing = False
        self.outer.bind("<Configure>", self._on_outer)
        self.body.bind("<Configure>", self._on_body)

    def pack(self, *args, **kwargs):
        return self.outer.pack(*args, **kwargs)

    def grid(self, *args, **kwargs):
        return self.outer.grid(*args, **kwargs)

    def _on_outer(self, _e=None) -> None:
        w, h = self.outer.winfo_width(), self.outer.winfo_height()
        if w <= 1 or h <= 1:
            return
        if self._auto_height:
            self.outer.itemconfigure(self._win, width=max(1, w - 2 * self._inset))
        else:
            self.outer.itemconfigure(self._win, width=max(1, w - 2 * self._inset),
                                     height=max(1, h - 2 * self._inset))
        self.outer.delete("rbg")
        pts = _round_points(0.5, 0.5, w - 0.5, h - 0.5, self._radius)
        self.outer.create_polygon(pts, fill=self._bg, outline=self._border, width=1, tags="rbg")

    def _on_body(self, _e=None) -> None:
        if not self._auto_height:
            return
        want = self.body.winfo_reqheight() + 2 * self._inset
        cur = int(float(self.outer.cget("height")))
        if want != cur:
            self.outer.configure(height=want)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _norm_url(u: str) -> str:
    return (u or "").strip().rstrip("/")


def load_registry() -> dict:
    data = _load_json(REGISTRY_PATH, None)
    if not isinstance(data, dict) or "contestants" not in data:
        data = {"version": 1, "contestants": {}}
    return data


def save_registry(data: dict) -> None:
    _save_json(REGISTRY_PATH, data)


def _python_exe() -> str:
    exe = ROOT / ".venv" / "Scripts" / "python.exe"
    return str(exe) if exe.exists() else sys.executable


def _models_from_info(info: dict) -> list[str]:
    """接口识别结果 → 可选模型列表（只能从这里选，不允许手填）。"""
    models = [str(x) for x in (info.get("available_models") or [])]
    if not models:
        det = str(info.get("model_detected") or "").strip()
        if det and "、" not in det and "…" not in det:
            models = [det]
    return models


def _ui_fp(fp: dict | None) -> str:
    if not fp:
        return "—"
    parts = []
    if fp.get("inputs_per_min") is not None:
        parts.append(f"输入{fp['inputs_per_min']}/分")
    if fp.get("jumps_per_min") is not None:
        parts.append(f"跳{fp['jumps_per_min']}/分")
    if fp.get("specials_per_min") is not None:
        parts.append(f"必杀{fp['specials_per_min']}/分")
    if fp.get("decision_ms"):
        parts.append(f"决策{fp['decision_ms']}ms")
    return " ".join(parts) or "—"


class ArenaUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.running = False
        self.carts: list[dict] = []
        self.sides: dict[int, dict] = {}
        self.lb_rows: dict[str, dict] = {}
        self._cart_adapter = "__init__"
        self.standby_proc: subprocess.Popen | None = None
        self.match_proc: subprocess.Popen | None = None
        self._closing = False
        self._standby_ready = False
        self._last_standby_try = 0.0
        root.title("AI-FIGHTER · AI 擂台 & 卡带机台")
        root.configure(bg=BG)
        root.geometry(f"{UI_W}x{UI_H}")
        root.minsize(UI_W - 16, 860)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        make_borderless(root)
        self._setup_style()
        self._build()
        self._poll_queue()
        self._ensure_builtin_pool()
        self._refresh_cartridges()
        self.refresh_tables()
        # 主窗口定位/完成无边框初始化后，中间立即停靠街机待机窗口（不再是一片黑）
        # 尽早拉起：待机子进程已改为延迟导入重模块，只加载 tkinter，约 1 秒内即可出现
        self.root.after(30, self._arm_standby)
        # 主窗口四个外角统一圆角；尺寸变化时重新裁切
        self._last_round_size: tuple[int, int] | None = None
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.after(80, lambda: round_window_corners(self.root, WINDOW_RADIUS))

    def _on_root_configure(self, e) -> None:
        if e.widget is not self.root:
            return
        size = (int(e.width), int(e.height))
        if size == self._last_round_size:
            return
        self._last_round_size = size
        self.root.after_idle(lambda: round_window_corners(self.root, WINDOW_RADIUS))

    # ------------------------------------------------------------------ 样式
    def _setup_style(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Arena.Treeview", background=PANEL2, fieldbackground=PANEL2, foreground=TXT,
                     rowheight=25, font=("Microsoft YaHei", 9), borderwidth=0)
        st.configure("Arena.Treeview.Heading", background="#1b2233", foreground=NEON,
                     font=("Microsoft YaHei", 9, "bold"), relief="flat", padding=(4, 4))
        st.map("Arena.Treeview", background=[("selected", "#1e3a5f")], foreground=[("selected", "#ffffff")])
        st.map("Arena.Treeview.Heading", background=[("active", "#243253")])
        st.layout("Arena.Treeview", [("Arena.Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Arena.TCombobox", fieldbackground=PANEL2, background="#1b2a44", foreground=TXT,
                     arrowcolor=NEON, bordercolor=BD, lightcolor=BD, darkcolor=BD, selectbackground=PANEL2,
                     selectforeground=TXT, padding=2)
        st.map("Arena.TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", TXT)],
               selectbackground=[("readonly", PANEL2)], selectforeground=[("readonly", TXT)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL2)
        self.root.option_add("*TCombobox*Listbox.foreground", TXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#1e3a5f")
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    def _btn(self, parent, text, cmd, bg="#1b2a44", fg=TXT, font=("Microsoft YaHei", 9, "bold"), pad=9):
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground="#28406b",
                         activeforeground="#ffffff", relief="flat", bd=0, highlightthickness=0,
                         font=font, padx=pad, pady=5, cursor="hand2", disabledforeground=DIM)

    def _entry(self, parent, textvariable, show=None, width=26):
        return tk.Entry(parent, width=width, textvariable=textvariable, bg=PANEL2, fg=TXT,
                        insertbackground=TXT, relief="flat", highlightthickness=1,
                        highlightbackground=BD, highlightcolor=NEON, font=("Consolas", 9), show=show)

    def _panel(self, parent, auto_height: bool = True, height: int = 140) -> RoundedPanel:
        return RoundedPanel(parent, bg=PANEL, border=BD, outer_bg=BG, radius=PANEL_RADIUS,
                            auto_height=auto_height, height=height)

    # ------------------------------------------------------------------ 整体布局
    def _win_btn(self, parent, text: str, cmd, danger: bool = False) -> tk.Button:
        b = tk.Button(parent, text=text, command=cmd, bg=BG, fg=DIM, activebackground="#2a3550",
                      activeforeground="#ffffff", relief="flat", bd=0, highlightthickness=0,
                      font=("Segoe UI Symbol", 10, "bold"), width=3, padx=3, pady=1, cursor="hand2")
        hover_bg = "#8a2330" if danger else "#223250"
        b.bind("<Enter>", lambda e: b.configure(bg=hover_bg, fg="#ffffff"))
        b.bind("<Leave>", lambda e: b.configure(bg=BG, fg=DIM))
        return b

    def _build(self) -> None:
        # ---------- 顶栏（无系统标题栏：窗口只保留最小化 / 关闭）
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=14, pady=(8, 6))
        self.topbar = top
        lab_title = tk.Label(top, text="AI-FIGHTER", bg=BG, fg=GOLD, font=("Arial Black", 16, "bold"))
        lab_title.pack(side="left")
        lab_sub = tk.Label(top, text="左栏配置 · 中间街机 · 右栏排名", bg=BG, fg=DIM,
                           font=("Microsoft YaHei", 9))
        lab_sub.pack(side="left", padx=(12, 0), pady=(6, 0))

        # 右上角窗口控制按钮：最小化 / 关闭（取消最大化，固定 1480×900 布局）
        B = self._win_btn
        self.btn_win_close = B(top, "✕", self._on_close, danger=True)
        self.btn_win_close.pack(side="right")
        self.btn_win_min = B(top, "—", lambda: minimize_window(self.root))
        self.btn_win_min.pack(side="right", padx=(1, 1))
        enable_drag(self.root, [top, lab_title, lab_sub])
        # F5 仍可手动刷新（界面上不再放刷新按钮；插卡/开打/循环赛结束会自动刷新）
        self.root.bind("<F5>", lambda e: self.refresh_all())

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        # 三列：左栏 378 ｜ 中间留空 680（街机窗口居中停靠）｜ 右栏 378；窗口变宽时多余空间只加到中间
        body.grid_columnconfigure(0, weight=0, minsize=SIDE_W)
        body.grid_columnconfigure(1, weight=1, minsize=CENTER_W)
        body.grid_columnconfigure(2, weight=0, minsize=SIDE_W)
        body.grid_rowconfigure(0, weight=1)
        self.left = tk.Frame(body, bg=BG, width=SIDE_W, height=10)
        self.left.grid(row=0, column=0, sticky="nsew", padx=(0, 0))
        self.right = tk.Frame(body, bg=BG, width=SIDE_W, height=10)
        self.right.grid(row=0, column=2, sticky="nsew", padx=(0, 0))
        self.left.pack_propagate(False)
        self.right.grid_propagate(False)

        self._build_left()
        self._build_right()

    # ------------------------------------------------------------------ 左栏：AI 擂台
    def _build_left(self) -> None:
        # ---- 卡带插槽
        pan = self._panel(self.left)
        pan.pack(fill="x", pady=(0, 8))
        pb = pan.body
        head = tk.Frame(pb, bg=PANEL)
        head.pack(fill="x", padx=12, pady=(9, 3))
        tk.Label(head, text="卡带插槽 · 自由插卡 / 切换", bg=PANEL, fg=GOLD,
                 font=("Microsoft YaHei", 10, "bold")).pack(side="left")
        self.v_cart_status = tk.StringVar(value="")
        self.lab_cart_status = tk.Label(head, textvariable=self.v_cart_status, bg=PANEL, fg=DIM,
                                        font=("Microsoft YaHei", 8))
        self.lab_cart_status.pack(side="right")

        row = tk.Frame(pb, bg=PANEL)
        row.pack(fill="x", padx=12, pady=(2, 2))
        tk.Label(row, text="当前卡带", bg=PANEL, fg=TXT, font=("Microsoft YaHei", 9)).pack(side="left")
        self.v_cart = tk.StringVar(value="")
        self.cb_cart = ttk.Combobox(row, textvariable=self.v_cart, state="readonly", width=23,
                                    style="Arena.TCombobox", font=("Microsoft YaHei", 9))
        self.cb_cart.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.cb_cart.bind("<<ComboboxSelected>>", self._on_cart_selected)

        brow = tk.Frame(pb, bg=PANEL)
        brow.pack(fill="x", padx=12, pady=(2, 4))
        self._btn(brow, "插入 ROM…", self.on_insert_rom, bg="#173a4a", fg=NEON).pack(side="left")
        self._btn(brow, "运行卡带", self.start_match, bg="#1f3b2a", fg=GREEN).pack(side="left", padx=(6, 0))
        self._btn(brow, "移除", self.on_remove_cart, bg="#2a1b2b", fg="#ff9f9f").pack(side="left", padx=(6, 0))

        self.v_cart_info = tk.StringVar(value="")
        tk.Label(pb, textvariable=self.v_cart_info, bg=PANEL, fg=TXT, font=("Microsoft YaHei", 8),
                 anchor="w", justify="left", wraplength=SIDE_W - 32).pack(fill="x", padx=12, pady=(1, 1))
        self.v_cart_note = tk.StringVar(value="")
        tk.Label(pb, textvariable=self.v_cart_note, bg=PANEL, fg=DIM, font=("Microsoft YaHei", 8),
                 anchor="w", justify="left", wraplength=SIDE_W - 32).pack(fill="x", padx=12, pady=(1, 7))

        # ---- 玩家配置 1P / 2P（窄栏改为上下堆叠）
        sides_pan = self._panel(self.left)
        sides_pan.pack(fill="x", pady=(0, 8))
        sb = sides_pan.body
        tk.Label(sb, text="玩家配置 · 1P / 2P（AI / CPU / 真人）",
                 bg=PANEL, fg=GOLD, font=("Microsoft YaHei", 10, "bold"), anchor="w").pack(
            fill="x", padx=12, pady=(8, 4))
        holder = tk.Frame(sb, bg=PANEL)
        holder.pack(fill="x", padx=10, pady=(0, 8))
        holder.grid_columnconfigure(0, weight=1)
        for side in (1, 2):
            self._build_side(holder, side, 0, ORANGE if side == 2 else NEON)

        # ---- 开战卡片：整块街机灯箱按钮，点击任意位置开始实时对战
        self._battle_hover = False
        self._battle_down = False
        self.btn_match = tk.Canvas(self.left, height=56, bg=BG, highlightthickness=0, bd=0,
                                   cursor="hand2")
        self.btn_match.pack(fill="x", pady=(0, 8))
        self.btn_match.bind("<Configure>", lambda e: self._draw_battle_button())
        self.btn_match.bind("<Enter>", self._battle_on_enter)
        self.btn_match.bind("<Leave>", self._battle_on_leave)
        self.btn_match.bind("<ButtonPress-1>", self._battle_on_press)
        self.btn_match.bind("<ButtonRelease-1>", self._battle_on_release)
        self.v_match_status = tk.StringVar(value="")

        # ---- 日志
        logp = self._panel(self.left, auto_height=False, height=200)
        logp.pack(fill="both", expand=True)
        lb = logp.body
        tk.Label(lb, text="擂台日志 / 观战播报", bg=PANEL, fg=GOLD, font=("Microsoft YaHei", 10, "bold"),
                 anchor="w").pack(fill="x", padx=12, pady=(8, 4))
        box = tk.Frame(lb, bg=PANEL)
        box.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.txt = tk.Text(box, height=8, bg="#0b1120", fg="#b9c7dd", insertbackground=TXT, relief="flat",
                           highlightthickness=1, highlightbackground=BD, font=("Consolas", 9), wrap="word")
        sb = tk.Scrollbar(box, command=self.txt.yview, bg=PANEL2, troughcolor="#0b1120", relief="flat")
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.txt.insert("end", "左栏：插卡/切游戏 → 配 1P/2P → 「开始实时对战」弹出街机窗口。\n"
                              "右栏：Elo 排名；用到的 AI 会自动按模型型号登记，「开始循环赛」两两对打后更新积分。\n")
        self.txt.configure(state="disabled")

    def _build_side(self, parent, side: int, col: int, accent: str) -> None:
        st: dict = {"side": side}
        self.sides[side] = st
        card_wrap = RoundedPanel(parent, bg=PANEL2, border=BD, outer_bg=PANEL,
                                 radius=CARD_RADIUS, auto_height=True, height=120)
        card_wrap.grid(row=side - 1, column=col, sticky="ew", padx=0,
                       pady=(0, 6) if side == 1 else (0, 0))
        card = card_wrap.body
        card.grid_columnconfigure(0, weight=1)
        st["card"] = card

        head = tk.Frame(card, bg=PANEL2)
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 2))
        tk.Label(head, text=f"{side}P 玩家", bg=PANEL2, fg=accent,
                 font=("Microsoft YaHei", 10, "bold")).pack(side="left")
        st["mode_var"] = tk.StringVar(value="AI")
        st["mode_cb"] = ttk.Combobox(head, textvariable=st["mode_var"], state="readonly", width=7,
                                     values=["AI", "真人"], style="Arena.TCombobox",
                                     font=("Microsoft YaHei", 9))
        st["mode_cb"].pack(side="right")
        st["mode_cb"].bind("<<ComboboxSelected>>", lambda e, s=side: self._on_side_mode(s))

        ai = tk.Frame(card, bg=PANEL2)
        ai.grid(row=1, column=0, sticky="ew", padx=10, pady=(2, 0))
        ai.grid_columnconfigure(1, weight=1)
        st["ai_frame"] = ai
        tk.Label(ai, text="AI 来源", bg=PANEL2, fg=TXT, font=("Microsoft YaHei", 9)).grid(
            row=0, column=0, sticky="w", pady=1)
        st["source_var"] = tk.StringVar(value="内置规则 AI")
        st["source_cb"] = ttk.Combobox(ai, textvariable=st["source_var"], state="readonly", width=22,
                                       values=["内置规则 AI", "OpenAI 兼容接口（HTTP）"],
                                       style="Arena.TCombobox", font=("Microsoft YaHei", 9))
        st["source_cb"].grid(row=0, column=1, sticky="w", padx=(6, 0), pady=1)
        st["source_cb"].bind("<<ComboboxSelected>>", lambda e, s=side: self._on_side_source(s))

        # 内置规则 AI
        bf = tk.Frame(ai, bg=PANEL2)
        bf.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        bf.grid_columnconfigure(1, weight=1)
        st["builtin_frame"] = bf
        tk.Label(bf, text="自适应打法 · 自己选队 · 非大模型", bg=PANEL2, fg=TXT,
                 font=("Microsoft YaHei", 9), anchor="w").grid(row=0, column=0, columnspan=2, sticky="w", pady=1)

        # HTTP AI
        hf = tk.Frame(ai, bg=PANEL2)
        hf.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        hf.grid_columnconfigure(1, weight=1)
        st["http_frame"] = hf
        tk.Label(hf, text="Base URL", bg=PANEL2, fg=TXT, font=("Microsoft YaHei", 9)).grid(
            row=0, column=0, sticky="w", pady=1)
        st["url_var"] = tk.StringVar(value="http://127.0.0.1:7180/v1")
        st["url_entry"] = self._entry(hf, st["url_var"], width=16)
        st["url_entry"].grid(row=0, column=1, sticky="ew", padx=(6, 0), pady=1)
        st["url_entry"].bind("<KeyRelease>", lambda e, s=side: self._update_http_identity(s))
        tk.Label(hf, text="API Key", bg=PANEL2, fg=TXT, font=("Microsoft YaHei", 9)).grid(
            row=1, column=0, sticky="w", pady=1)
        st["key_var"] = tk.StringVar(value="")
        self._entry(hf, st["key_var"], show="•", width=16).grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=1)
        btn_rec = self._btn(hf, "识别模型", lambda s=side: self._recognize_side(s), bg="#173a4a", fg=NEON,
                            font=("Microsoft YaHei", 8, "bold"), pad=6)
        btn_rec.grid(row=2, column=0, sticky="w", pady=(3, 1))
        st["btn_rec"] = btn_rec
        st["model_var"] = tk.StringVar(value="")
        st["model_cb"] = ttk.Combobox(hf, textvariable=st["model_var"], state="readonly", width=14,
                                      values=[], style="Arena.TCombobox", font=("Consolas", 9))
        st["model_cb"].grid(row=2, column=1, sticky="ew", padx=(6, 0), pady=(3, 1))
        st["model_cb"].bind("<<ComboboxSelected>>", lambda e, s=side: self._update_http_identity(s))
        st["http_status_var"] = tk.StringVar(value="填写接口后点「识别模型」；模型只能从接口返回列表里选")
        st["http_status_lbl"] = tk.Label(hf, textvariable=st["http_status_var"], bg=PANEL2, fg=DIM,
                                         font=("Microsoft YaHei", 8), anchor="w", justify="left", wraplength=SIDE_W - 64)
        st["http_status_lbl"].grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))
        st["models"] = []
        st["info"] = None
        st["recognized_url"] = None

        st["ident_bar"] = tk.Label(card, text="", bg=PANEL2, fg=DIM, font=("Microsoft YaHei", 9, "bold"),
                                   anchor="w", justify="left", wraplength=SIDE_W - 56)
        st["ident_bar"].grid(row=2, column=0, sticky="ew", padx=10, pady=(4, 8))

    # ------------------------------------------------------------------ 右栏：排名（无需单独报名）
    def _build_right(self) -> None:
        self.right.grid_columnconfigure(0, weight=1)
        self.right.grid_rowconfigure(0, weight=1)

        p4 = self._panel(self.right, auto_height=False, height=600)
        p4.grid(row=0, column=0, sticky="nsew")
        rb = p4.body
        rb.grid_columnconfigure(0, weight=1)
        rb.grid_rowconfigure(3, weight=1)
        head = tk.Frame(rb, bg=PANEL)
        head.grid(row=0, column=0, sticky="ew", padx=12, pady=(9, 1))
        tk.Label(head, text="排名 · Elo 排行榜", bg=PANEL, fg=GOLD, font=("Microsoft YaHei", 11, "bold")).pack(
            side="left")
        self.btn_run = self._btn(head, "开始循环赛", self.start_run, bg="#2a1b4d", fg=GOLD,
                                 font=("Microsoft YaHei", 9, "bold"), pad=8)
        self.btn_run.pack(side="right")
        self.v_updated = tk.StringVar(value="")
        tk.Label(rb, textvariable=self.v_updated, bg=PANEL, fg=DIM, font=("Microsoft YaHei", 8),
                 anchor="w", justify="left", wraplength=SIDE_W - 32).grid(
            row=1, column=0, sticky="w", padx=12, pady=(0, 2))
        tk.Label(rb, text="AI 身份自动来自左侧配置与接口识别（模型型号）；用过的 AI 会自动登记，唯一内置基准 KOF97FBBot 常驻。",
                 bg=PANEL, fg=DIM, font=("Microsoft YaHei", 8), anchor="w", justify="left",
                 wraplength=SIDE_W - 32).grid(
            row=2, column=0, sticky="w", padx=12, pady=(0, 6))
        cols = ("rank", "model", "elo", "matches", "wl", "wr")
        self.tree_lb = ttk.Treeview(rb, columns=cols, show="headings", style="Arena.Treeview",
                                    height=16, selectmode="browse")
        for cid, text, w, anchor in (("rank", "#", 24, "center"), ("model", "模型型号", 128, "w"),
                                      ("elo", "Elo", 42, "center"), ("matches", "场次", 34, "center"),
                                      ("wl", "胜-负-平", 60, "center"), ("wr", "胜率", 44, "center")):
            self.tree_lb.heading(cid, text=text, anchor=anchor)
            self.tree_lb.column(cid, width=w, minwidth=w, anchor=anchor, stretch=(cid == "model"))
        self.tree_lb.grid(row=3, column=0, sticky="nsew", padx=12, pady=(0, 4))
        self.tree_lb.bind("<<TreeviewSelect>>", self._on_lb_select)
        self.v_lb_detail = tk.StringVar(value="")
        tk.Label(rb, textvariable=self.v_lb_detail, bg=PANEL, fg=TXT, font=("Microsoft YaHei", 8),
                 anchor="w", justify="left", wraplength=SIDE_W - 32).grid(
            row=4, column=0, sticky="w", padx=12, pady=(4, 2))
        tk.Label(rb, text="Elo：K=32，初始 1500，胜 1 分 / 平 0.5 分 · 先胜 2 回合 · 数据 out\\arena\\leaderboard.md\n"
                          "「开始循环赛」用已登记的 AI 两两对打；单独开一局实时对战不会改 Elo。",
                 bg=PANEL, fg=DIM, font=("Microsoft YaHei", 8), anchor="w", justify="left",
                 wraplength=SIDE_W - 32).grid(
            row=5, column=0, sticky="w", padx=12, pady=(0, 9))

    # ------------------------------------------------------------------ 卡带插槽
    def _cart_display(self, c: dict) -> str:
        return f"{c['title']}  [{c['id']} · {c['system_name']}]"

    def _refresh_cartridges(self, select_id: str | None = None) -> None:
        self.carts = list_cartridges()
        kinds = []
        if not self.carts:
            self.cb_cart.configure(values=[])
            self.v_cart.set("")
            self.v_cart_info.set("卡带架是空的：点「插入 ROM…」或把 ROM 放进项目 roms\\ 目录")
            self.v_cart_note.set("")
            self._apply_cart_capabilities(None)
            return
        act = select_id
        if act is None:
            cur = active_cartridge()
            act = cur["id"] if cur else None
        idx = 0
        for i, c in enumerate(self.carts):
            kinds.append(self._cart_display(c))
            if c["id"] == act:
                idx = i
        self.cb_cart.configure(values=kinds)
        self.cb_cart.current(idx)
        cart = self.carts[idx]
        if cart["id"] != act:
            try:
                set_active(cart["id"])
            except Exception:
                pass
        self._apply_cart(cart)

    def _apply_cart(self, cart: dict | None) -> None:
        if cart is None:
            self.v_cart_info.set("未插卡带")
            self.v_cart_note.set("")
            if self._cart_adapter != None:  # noqa: E711
                self._apply_cart_capabilities(None, reset_modes=True)
                self._cart_adapter = None
            return
        self.v_cart_info.set(f"{cart['system_name']} · {cart['adapter_label']} · {cart['path']}")
        note = cart.get("load_note") or cart.get("note") or ""
        self.v_cart_note.set(note)
        adapter = cart.get("adapter")
        reset_modes = adapter != self._cart_adapter
        self._apply_cart_capabilities(cart, reset_modes=reset_modes)
        self._cart_adapter = adapter

    def _on_cart_selected(self, _e=None) -> None:
        i = self.cb_cart.current()
        if not (0 <= i < len(self.carts)):
            return
        cart = self.carts[i]
        try:
            cart = set_active(cart["id"])
        except Exception as e:  # noqa: BLE001
            self._set_cart_status(f"切换失败：{e}", RED)
            return
        self._apply_cart(cart)
        self._set_cart_status(f"已插卡：{cart['id']}", GREEN)
        self.log(f"[卡带] 已切换当前游戏 → {cart['title']}（{cart['adapter_label']}）")

    def _set_cart_status(self, text: str, color: str = DIM) -> None:
        self.v_cart_status.set(text)
        self.lab_cart_status.configure(fg=color)

    def on_insert_rom(self) -> None:
        path = filedialog.askopenfilename(
            title="插入 ROM 卡带（FBNeo 街机 .zip / NES .nes）",
            filetypes=[("模拟器 ROM", "*.zip *.nes"), ("FBNeo 街机 zip", "*.zip"),
                       ("NES ROM", "*.nes"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            cart = add_rom_file(path)
        except Exception as e:  # noqa: BLE001
            self._set_cart_status(f"插入失败：{e}", RED)
            self.log(f"[卡带] 插入失败：{e}")
            return
        self._refresh_cartridges(select_id=cart["id"])
        self._set_cart_status(f"已插入：{cart['id']}", GREEN)
        self.log(f"[卡带] 已插入 ROM：{cart['title']} · {cart['filename']}（{cart['adapter_label']}）")
        if not cart.get("can_load", True):
            self.log(f"[卡带] 注意：{cart.get('load_note')}")

    def on_remove_cart(self) -> None:
        cart = active_cartridge()
        if not cart:
            return
        remove_cartridge(cart["id"])
        self.log(f"[卡带] 已从卡带架移除：{cart['id']}（磁盘上的 ROM 文件未删除）")
        self._refresh_cartridges()
        self._set_cart_status(f"已移除：{cart['id']}", ORANGE)

    def _apply_cart_capabilities(self, cart: dict | None, reset_modes: bool = False) -> None:
        """按卡带适配器限制 1P/2P 可选玩家类型（KOF97 全开放；其他卡带只做真人/CPU 基础运行）。"""
        if cart is None:
            p1_modes, p2_modes = ["真人"], ["CPU"]
            ai_kit = []
        else:
            p1_modes = list(cart.get("p1_modes") or ["真人"])
            p2_modes = list(cart.get("p2_modes") or ["CPU"])
            ai_kit = list(cart.get("ai_kit") or [])
        for side, modes, default in ((1, p1_modes, p1_modes[0]), (2, p2_modes, p2_modes[0])):
            st = self.sides.get(side)
            if not st:
                continue
            # 换卡带时用该卡带的默认玩家类型（KOF97 → 双 AI；通用 → 1P 真人 / 2P CPU）；
            # 同一卡带内刷新则保留当前选择（前提是仍被支持）
            cur = st["mode_var"].get()
            st["mode_cb"].configure(values=modes)
            if reset_modes or cur not in modes:
                st["mode_var"].set("AI" if "AI" in modes else default)
            # AI 来源只保留该卡带支持的接入方式
            if "AI" in modes:
                sources = ["内置规则 AI"]
                if "http" in ai_kit:
                    sources.append("OpenAI 兼容接口（HTTP）")
                if reset_modes or st["source_var"].get() not in sources:
                    st["source_var"].set(sources[0])
                st["source_cb"].configure(values=sources, state="readonly")
            self._on_side_mode(side)

    # ------------------------------------------------------------------ 玩家侧配置联动
    def _side_mode(self, side: int) -> str:
        return MODE_KEY.get(self.sides[side]["mode_var"].get(), "ai")

    def _side_source(self, side: int) -> str:
        return "http" if "HTTP" in self.sides[side]["source_var"].get() else "builtin"

    def _on_side_mode(self, side: int) -> None:
        st = self.sides[side]
        mode = self._side_mode(side)
        if mode == "ai":
            st["ai_frame"].grid()
            self._on_side_source(side)
            return
        st["ai_frame"].grid_remove()
        if mode == "human":
            hint = "真人键盘：W A S D + J/K/L/U（开打后接管，选人排序由机台自动完成）" if side == 1 \
                else "真人键盘：方向键 + 1/2/3/4（开打后接管，选人排序由机台自动完成）"
            st["ident_bar"].configure(text=hint, fg=ORANGE)
        else:
            if side == 1:
                st["ident_bar"].configure(
                    text="CPU：本地规则引擎代打 1P（KOF97 原生 CPU 只占 2P 位），无需 AI 设置", fg=GOLD)
            else:
                st["ident_bar"].configure(text="CPU：游戏内置 2P CPU 控制", fg=DIM)

    def _on_side_source(self, side: int) -> None:
        st = self.sides[side]
        src = self._side_source(side)
        if src == "builtin":
            st["http_frame"].grid_remove()
            st["builtin_frame"].grid()
            st["ident_bar"].configure(text=f"身份：{builtin_model_id('adaptive')}（内置自适应规则引擎，非大模型）", fg=NEON)
        else:
            st["builtin_frame"].grid_remove()
            st["http_frame"].grid()
            self._update_http_identity(side)

    def _update_http_identity(self, side: int) -> None:
        st = self.sides[side]
        url = _norm_url(st["url_var"].get())
        models = st.get("models") or []
        model = st["model_var"].get().strip()
        if url and st.get("recognized_url") == url and model and model in models:
            st["identity_ok"] = True
            st["ident_bar"].configure(text=f"身份（模型型号）：{model}", fg=GREEN)
        else:
            st["identity_ok"] = False
            st["ident_bar"].configure(text="身份未识别：填 Base URL 后点「识别模型」，只能使用接口返回的模型型号", fg=DIM)

    def _recognize_side(self, side: int) -> None:
        st = self.sides[side]
        url = st["url_var"].get().strip()
        key = st["key_var"].get().strip() or None
        if not url:
            st["http_status_var"].set("请先填写 Base URL，例如 http://127.0.0.1:7180/v1")
            st["http_status_lbl"].configure(fg=RED)
            return
        st["btn_rec"].configure(state="disabled", text="识别中…")
        st["http_status_var"].set("正在握手：GET /models（失败则 chat 探测）…")
        st["http_status_lbl"].configure(fg=NEON)
        st["recognized_url"] = None
        st["models"] = []
        st["model_cb"].configure(values=[])
        st["model_var"].set("")
        self._update_http_identity(side)

        def work():
            try:
                info = identify_http(url, key, None)
            except Exception as e:  # noqa: BLE001
                info = {"available_models": [], "model_detected": None, "detect_error": str(e),
                        "detect_method": "失败"}
            self.q.put(("side_recognize_done", {"side": side, "url": url, "info": info}))

        threading.Thread(target=work, daemon=True).start()

    def _handle_side_recognize(self, payload: dict) -> None:
        side = payload["side"]
        st = self.sides.get(side)
        if not st:
            return
        info = payload["info"]
        st["btn_rec"].configure(state="normal", text="识别模型")
        if _norm_url(payload["url"]) != _norm_url(st["url_var"].get()):
            st["http_status_var"].set("接口地址已变化，请重新点「识别模型」")
            st["http_status_lbl"].configure(fg=ORANGE)
            self._update_http_identity(side)
            return
        models = _models_from_info(info)
        st["info"] = info
        st["models"] = models
        st["model_cb"].configure(values=models)
        if models:
            st["model_var"].set(models[0])
            st["recognized_url"] = _norm_url(payload["url"])
            extra = f"（接口返回 {len(models)} 个，可下拉选择）" if len(models) > 1 else ""
            st["http_status_var"].set(f"✅ 识别成功：{models[0]}{extra} · 方式 {info.get('detect_method') or '接口'}")
            st["http_status_lbl"].configure(fg=GREEN)
        else:
            st["model_var"].set("")
            st["recognized_url"] = None
            err = info.get("detect_error") or "接口没有返回 model（/models 与 chat 响应都没有）"
            st["http_status_var"].set(f"❌ 未识别到模型：{err}")
            st["http_status_lbl"].configure(fg=RED)
        self._update_http_identity(side)

    def _collect_side(self, side: int) -> dict:
        """校验一侧配置；AI 侧必须完成 AI 设置，HTTP 必须已识别并从返回列表选择模型。"""
        st = self.sides[side]
        mode = self._side_mode(side)
        if mode != "ai":
            return {"mode": mode}
        src = self._side_source(side)
        if src == "builtin":
            return {"mode": "ai", "kind": "builtin", "profile": "adaptive",
                    "identity": builtin_model_id("adaptive")}
        url = st["url_var"].get().strip()
        key = st["key_var"].get().strip()
        if not url:
            raise ValueError(f"{side}P：选择 HTTP AI 必须填写 Base URL")
        if st.get("recognized_url") != _norm_url(url):
            raise ValueError(f"{side}P：请先点「识别模型」完成握手（接口或地址变化后需重新识别）")
        models = st.get("models") or []
        model = st["model_var"].get().strip()
        if not models or model not in models:
            raise ValueError(f"{side}P：必须从接口识别出的模型列表中选择模型（不允许手填 ID/名称）")
        return {"mode": "ai", "kind": "http", "url": url, "key": key, "model": model, "identity": model,
                "info": st.get("info") or {"available_models": models, "model_detected": model,
                                           "detect_method": "接口识别"}}

    # ------------------------------------------------------------------ 自动登记（替代原来的报名/报名列表）
    def _ensure_builtin_pool(self) -> None:
        """内置自适应规则 AI（KOF97FBBot）常驻可选池，保证「开始循环赛」至少有本地基准参赛。"""
        reg = load_registry()
        changed = False
        lb = Leaderboard()
        for profile, desc in BUILTIN_DESC.items():
            mid = builtin_model_id(profile)
            if mid in reg["contestants"]:
                lb.ensure_player(reg["contestants"][mid])
                continue
            rec = canonical_builtin_record(profile, note=desc)
            rec["joined_at"] = _now()
            reg["contestants"][mid] = rec
            lb.ensure_player(rec)
            changed = True
        if changed:
            save_registry(reg)
            lb.save()

    def _register_ai_cfg(self, cfg: dict) -> dict | None:
        """把实际用到/配置好的 AI 按识别出的模型型号自动登记到排行榜池（无需手动报名）。"""
        if cfg.get("mode") != "ai":
            return None
        try:
            if cfg.get("kind") == "builtin":
                rec = canonical_builtin_record(cfg["profile"], note=BUILTIN_DESC.get(cfg["profile"], ""))
            else:
                rec = canonical_http_record(cfg["url"], cfg.get("key") or None,
                                            cfg.get("info") or {}, cfg.get("model"))
        except Exception as e:  # noqa: BLE001
            self.log(f"[模型] 自动登记失败：{e}")
            return None
        reg = load_registry()
        old = reg["contestants"].get(rec["id"])
        existed = old is not None
        rec["joined_at"] = (old or {}).get("joined_at") or _now()
        reg["contestants"][rec["id"]] = rec
        save_registry(reg)
        lb = Leaderboard()
        lb.ensure_player(rec)
        lb.save()
        if not existed:
            src = "内置规则" if rec.get("kind") == "builtin" else f"接口识别 · {rec.get('detect_method') or 'HTTP'}"
            self.log(f"[模型] 已自动登记：{rec['id']}（{src}）")
        return rec

    def _sync_current_ai_to_registry(self) -> None:
        """把当前左侧配置且校验通过的 AI 侧同步进排行榜池。"""
        changed = False
        for side in (1, 2):
            if self._side_mode(side) != "ai":
                continue
            try:
                cfg = self._collect_side(side)
            except ValueError:
                continue
            if self._register_ai_cfg(cfg) is not None:
                changed = True
        if changed:
            self.refresh_tables()

    # ------------------------------------------------------------------ 开战
    # ---- 开战街机灯箱按钮
    def _battle_on_enter(self, _e=None):
        self._battle_hover = True
        self._draw_battle_button()

    def _battle_on_leave(self, _e=None):
        self._battle_hover = False
        self._battle_down = False
        self._draw_battle_button()

    def _battle_on_press(self, _e=None):
        self._battle_down = True
        self._draw_battle_button()

    def _battle_on_release(self, e=None):
        was_down = self._battle_down
        self._battle_down = False
        self._draw_battle_button()
        if not was_down or e is None:
            return
        # 只有仍在按钮范围内抬起才触发
        x0, y0 = self.btn_match.winfo_rootx(), self.btn_match.winfo_rooty()
        w, h = self.btn_match.winfo_width(), self.btn_match.winfo_height()
        if x0 <= e.x_root < x0 + w and y0 <= e.y_root < y0 + h:
            self.start_match()

    def _draw_battle_button(self) -> None:
        cv = self.btn_match
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 80:
            return
        pad = 4
        x0, y0, x1, y1 = pad, 4, w - pad, h - 4
        hover = self._battle_hover and not self._battle_down
        down = self._battle_down

        # 亮金底色让开战入口更显眼；圆角与面板保持同一套 10px 圆角
        if down:
            fill, border, accent = "#e3b12a", "#b7891c", "#0b5e6c"
            text_col, shadow_col = "#171002", "#b8891c"
            offset = 1
        elif hover:
            fill, border, accent = "#ffe36b", "#fff2b0", "#0b7080"
            text_col, shadow_col = "#141002", "#c79a26"
            offset = 0
        else:
            fill, border, accent = "#ffd23f", "#ffe07a", "#0d6f7f"
            text_col, shadow_col = "#1a1304", "#c79a26"
            offset = 0

        cv.create_polygon(_round_points(x0, y0, x1, y1, PANEL_RADIUS),
                          fill=fill, outline=border, width=2)
        # 左右各两小段深青像素短线作克制的街机点缀
        mid = (y0 + y1) // 2
        cv.create_line(x0 + 12, mid - 8, x0 + 12, mid + 8, fill=accent, width=2)
        cv.create_line(x0 + 17, mid - 8, x0 + 17, mid + 8, fill=accent, width=1)
        cv.create_line(x1 - 12, mid - 8, x1 - 12, mid + 8, fill=accent, width=2)
        cv.create_line(x1 - 17, mid - 8, x1 - 17, mid + 8, fill=accent, width=1)
        # 深色粗体字 + 一层暖色投影
        ty = h // 2 + offset
        label = "▶ 开始实时对战"
        font = ("Microsoft YaHei", 12, "bold")
        cv.create_text(w // 2 + 1, ty + 2, text=label, font=font, fill=shadow_col)
        cv.create_text(w // 2, ty, text=label, font=font, fill=text_col)

    def _set_match_status(self, text: str, color: str = DIM) -> None:
        # 开战卡片已改为街机灯箱按钮，不再在卡片内显示状态行；状态仍记录在变量里并同步滚进擂台日志
        self.v_match_status.set(text)

    # ------------------------------------------------------------------ 中间停靠的街机待机窗口
    def _arm_standby(self) -> None:
        self._standby_ready = True
        self._ensure_standby()

    def _ensure_standby(self) -> None:
        """中间空位常驻街机外壳：启动即显示待机画面；没有正式对战/循环赛时才拉起。"""
        if self._closing or not self._standby_ready:
            return
        if self.match_proc is not None and self.match_proc.poll() is None:
            return
        if self.standby_proc is not None and self.standby_proc.poll() is None:
            return
        if self.running:
            return
        now = time.monotonic()
        if now - self._last_standby_try < 1.2:
            return
        self._last_standby_try = now
        cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "arcade_kof97_fb.py"),
               "--standby", "--owner-hwnd", str(hwnd_of(self.root))]
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        try:
            self.standby_proc = subprocess.Popen(
                cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:  # noqa: BLE001
            self.standby_proc = None
            self.log(f"[街机] 待机窗口启动失败：{e}")

    @staticmethod
    def _kill_tree(p: subprocess.Popen | None) -> None:
        """结束子进程及其由 .venv python 启动器派生的真实 Python 子进程。"""
        if p is None or p.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=4)
            except Exception:  # noqa: BLE001
                pass
        try:
            p.wait(timeout=1.0)
        except Exception:  # noqa: BLE001
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass

    def _stop_standby(self) -> None:
        """结束待机外壳（开打前/主窗口关闭时）。"""
        p = self.standby_proc
        self.standby_proc = None
        self._kill_tree(p)

    def _on_close(self) -> None:
        self._closing = True
        self._stop_standby()
        self._kill_tree(self.match_proc)
        self.match_proc = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def start_match(self) -> None:
        cart = active_cartridge()
        if not cart:
            self._set_match_status("没有卡带：请先插入 ROM 或把 ROM 放进 roms\\", RED)
            self.log("[对战] 没有可用卡带")
            return
        if not cart.get("can_load", True):
            self._set_match_status(f"卡带无法加载：{cart.get('load_note')}", RED)
            self.log(f"[对战] 卡带无法加载：{cart.get('load_note')}")
            return
        try:
            p1 = self._collect_side(1)
            p2 = self._collect_side(2)
        except ValueError as e:
            self._set_match_status(str(e), RED)
            self.log(f"[对战] 配置不完整：{e}")
            return

        adapter = cart.get("adapter")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

        if adapter == "kof97":
            # 模式边界（UI 下拉已限制，这里再兜一层）
            if p1["mode"] not in ("ai", "cpu", "human") or p2["mode"] not in ("ai", "cpu", "human"):
                self._set_match_status("KOF97 不支持该玩家类型组合（1P/2P 可选 AI/CPU/真人，但 CPU 含义不同）", RED)
                return
            # 两边都是 AI 时必须两边各自完成 AI 设置（_collect_side 已分别校验）；
            # 实际用到的 AI 自动登记进排行榜池（替代原来的手动报名/报名列表）
            for cfg in (p1, p2):
                if cfg["mode"] == "ai":
                    self._register_ai_cfg(cfg)
            self.refresh_tables()
            cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "arcade_kof97_fb.py"),
                   "--rom", cart["path"], "--p1-mode", p1["mode"], "--p2-mode", p2["mode"],
                   "--owner-hwnd", str(hwnd_of(self.root))]
            for side, cfg in ((1, p1), (2, p2)):
                if cfg["mode"] != "ai":
                    continue
                cmd += [f"--p{side}-ai-kind", cfg["kind"]]
                if cfg["kind"] == "builtin":
                    cmd += [f"--p{side}-profile", cfg["profile"]]
                else:
                    cmd += [f"--p{side}-url", cfg["url"], f"--p{side}-model", cfg["model"]]
                    if cfg.get("key"):
                        cmd += [f"--p{side}-key", cfg["key"]]

            def desc(cfg: dict, side: int) -> str:
                if cfg["mode"] == "human":
                    return "真人"
                if cfg["mode"] == "cpu":
                    return "CPU(本地代打)" if side == 1 else "CPU(原生)"
                return ("AI·" if cfg["kind"] == "builtin" else "AI(HTTP)·") + cfg["identity"]

            label = f"{desc(p1, 1)} vs {desc(p2, 2)}"
            self._set_match_status("正在启动街机窗口…", NEON)
            self.log(f"\n===== {_now()} 开始对战：{label} ｜ 卡带 {cart['id']} =====")
            self.log(f"[对战] 1P = {desc(p1, 1)} ｜ 2P = {desc(p2, 2)}")
            if p1["mode"] == "human" or p2["mode"] == "human":
                self.log("[对战] 真人键盘：1P = W A S D + J/K/L/U ｜ 2P = 方向键 + 1/2/3/4（选人/排序由机台自动完成）")
            if p1["mode"] == "cpu" or p2["mode"] == "cpu":
                self.log("[对战] CPU 说明：1P CPU = 本地规则引擎代打（自适应）；2P CPU = KOF97 原生内置 CPU")
            if (p1["mode"] == "ai" and p1["kind"] == "http") or (p2["mode"] == "ai" and p2["kind"] == "http"):
                self.log("[对战] HTTP AI 每约 20 帧同步询问一次模型，模型响应慢时画面会跟着停顿等待（双方同时停，公平）")
            log_path = ARENA_DIR / "last_match.log"
        else:
            # 通用卡带运行（没有专属 AI 适配器）：只允许 真人(1P) + CPU/真人(2P)
            if p1["mode"] != "human":
                self._set_match_status(f"{cart['title']} 暂无 AI 适配，1P 只能选真人", ORANGE)
                self.log(f"[对战] {cart['adapter_label']} 目前只支持真人操控，AI 适配仅 KOF97 已完成")
                return
            if adapter == "stb" and p2["mode"] == "cpu":
                self._set_match_status("Super Tilt Bro 是本地双人游戏，2P 请选真人", ORANGE)
                return
            cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "cartridge_window.py"),
                   "--cartridge", cart["id"], "--p2-mode", p2["mode"]]
            label = f"通用运行 · 1P 真人 vs 2P {('CPU' if p2['mode']=='cpu' else '真人')} · {cart['title']}"
            self._set_match_status("正在启动卡带窗口…", NEON)
            self.log(f"\n===== {_now()} 运行卡带：{cart['title']}（{cart['adapter_label']}）=====")
            self.log(f"[卡带] {label}")
            if not cart.get("ai"):
                self.log(f"[卡带] 说明：{cart.get('note') or cart.get('load_note')}")
            log_path = ARENA_DIR / "last_cartridge.log"

        # KOF97 对局窗口仍为内嵌子窗口：保留中间待机外壳垫在下面，等新对局窗口嵌入后直接盖住它，
        # 这样启动新对局的首 1~2 秒不会出现整块中间黑屏；对局窗口关闭后自然重新露出待机外壳（不用重启待机进程）。
        if adapter != "kof97":
            self._stop_standby()
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:  # noqa: BLE001
            self._set_match_status(f"启动失败：{e}", RED)
            self.log(f"[对战] 启动失败：{e}")
            return

        self.match_proc = proc
        self._set_match_status(f"已启动窗口 PID {proc.pid} · {label}", GREEN)
        self.log(f"[对战] 已启动进程 PID {proc.pid}（独立窗口）")

        def pump() -> None:
            assert proc.stdout is not None
            try:
                with open(log_path, "w", encoding="utf-8") as f:
                    for line in proc.stdout:
                        f.write(line)
                        f.flush()
                        self.q.put(("log", line.rstrip("\r\n")))
            except Exception:  # noqa: BLE001
                pass
            rc = proc.wait()
            self.q.put(("match_exit", {"rc": rc, "label": label, "cart": cart["id"], "pid": proc.pid}))

        threading.Thread(target=pump, daemon=True).start()

    # ------------------------------------------------------------------ 刷新表格 & 日志
    def refresh_all(self) -> None:
        self._refresh_cartridges(select_id=active_cartridge()["id"] if active_cartridge() else None)
        self.refresh_tables()

    def refresh_tables(self) -> None:
        # 排行榜
        lb = Leaderboard()
        sel = self.tree_lb.selection()
        keep = sel[0] if sel else None
        for i in self.tree_lb.get_children():
            self.tree_lb.delete(i)
        self.lb_rows = {}
        for rank, p in enumerate(lb.ranking(), 1):
            m = int(p.get("matches", 0))
            w, l, d = int(p.get("wins", 0)), int(p.get("losses", 0)), int(p.get("draws", 0))
            wr = f"{(w + 0.5 * d) / m * 100:.0f}%" if m else "—"
            pid = p["id"]
            mid = self.tree_lb.insert("", "end", iid=pid, values=(
                rank, pid, f"{p.get('elo', 1500):.0f}", m, f"{w}-{l}-{d}", wr))
            self.lb_rows[mid] = p
        self.v_updated.set(f"更新：{lb.data.get('updated') or '暂无对局'} · 先胜 {lb.data.get('last_first_to', 2)} 回合")
        if keep and self.tree_lb.exists(keep):
            self.tree_lb.selection_set(keep)
            self._on_lb_select()
        elif self.lb_rows:
            first = next(iter(self.lb_rows))
            self.tree_lb.selection_set(first)
            self._on_lb_select()
        else:
            self.v_lb_detail.set("还没有排行榜数据：在左侧配置 AI 并开打/点「开始循环赛」两两对打后会更新。")

    def _on_lb_select(self, _e=None) -> None:
        sel = self.tree_lb.selection()
        if not sel:
            return
        p = self.lb_rows.get(sel[0])
        if not p:
            return
        badge = UI_STATUS.get(p.get("model_status", ""), p.get("model_status", ""))
        m = int(p.get("matches", 0))
        w, l, d = int(p.get("wins", 0)), int(p.get("losses", 0)), int(p.get("draws", 0))
        wr = f"{(w + 0.5 * d) / m * 100:.0f}%" if m else "—"
        self.v_lb_detail.set(
            f"{p['id']} · {badge} · 峰值 {p.get('peak_elo', 1500):.0f} · 回合 {int(p.get('rounds_won', 0))}:"
            f"{int(p.get('rounds_lost', 0))} · 胜率 {wr} · 打法指纹 {_ui_fp(p.get('fingerprint'))}")

    def log(self, text: str) -> None:
        self.txt.configure(state="normal")
        self.txt.insert("end", text + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log(payload)
                elif kind == "side_recognize_done":
                    self._handle_side_recognize(payload)
                elif kind == "match_exit":
                    d = payload
                    rc = d.get("rc")
                    if self.match_proc is not None and self.match_proc.pid == d.get("pid"):
                        self.match_proc = None
                    self.log(f"—— 窗口已关闭（{d.get('label')}，退出码 {rc}）——")
                    self._set_match_status(f"窗口已关闭（退出码 {rc}）· 可再次开打", GOLD if rc == 0 else ORANGE)
                    self._last_standby_try = 0.0
                    self._ensure_standby()
                elif kind == "run_done":
                    self.running = False
                    self.btn_run.configure(state="normal", text="开始循环赛")
                    rc = payload
                    self.log(f"—— 循环赛结束（退出码 {rc}），排行榜已刷新 ——")
                    self.refresh_tables()
        except queue.Empty:
            pass
        self._ensure_standby()
        self.root.after(120, self._poll_queue)

    # ------------------------------------------------------------------ 循环赛
    def start_run(self) -> None:
        if self.running:
            return
        # 把左侧当前配置好的 AI 自动登记进排行榜池（无需报名表单/报名列表）
        self._sync_current_ai_to_registry()
        reg = load_registry()
        if len(reg["contestants"]) < 2:
            self.log("[run] 至少要有 2 个不同的 AI 模型才能开赛——在左侧给 1P/2P 配置内置 KOF97FBBot 或不同的 HTTP 模型并确保校验通过。")
            return
        self.running = True
        self.btn_run.configure(state="disabled", text="循环赛中…")
        cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "arena.py"), "run", "--first-to", "2",
               "--decide-every", "20"]
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        self.log(f"\n===== {_now()} 开始循环赛（{len(reg['contestants'])} 名选手两两对打，先胜 2 回合）=====")

        def work():
            try:
                proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                assert proc.stdout is not None
                for line in proc.stdout:
                    self.q.put(("log", line.rstrip("\r\n")))
                rc = proc.wait()
            except Exception as e:  # noqa: BLE001
                self.q.put(("log", f"[run] 启动失败: {e}"))
                rc = -1
            self.q.put(("run_done", rc))

        threading.Thread(target=work, daemon=True).start()


def main() -> None:
    root = tk.Tk()
    ui = ArenaUI(root)
    root.update_idletasks()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"+{max(0, (sw - UI_W) // 2)}+{max(0, (sh - 40 - UI_H) // 2 - 6)}")
    finalize_borderless(root)
    round_window_corners(root, WINDOW_RADIUS)
    if os.environ.get("ARENA_UI_AUTORUN") == "1":
        root.after(800, ui.start_run)
    root.mainloop()


if __name__ == "__main__":
    main()