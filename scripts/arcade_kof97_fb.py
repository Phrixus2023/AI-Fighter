"""街机厅实时对战窗口：仿街机框体 + 两个手柄的实时按键反馈 + 帧级 AI（含必杀技）。

布局（自上而下）：
  ┌ AI-FIGHTER 霓虹招牌 ┐
  ├ 街机屏幕背面框（608×448，FBNeo 原生画面 ×2）─┤
  └ 控制台：左「1P · AI」手柄可视化（精确到每一帧的摇杆方向 + A/B/C/D 按键）┘
           右「2P · CPU」手柄可视化（方向由走位推断，按键由引擎内部驱动不对外暴露）

每帧：读 68K RAM → KOF97FBBot（普通技 + 236+A 气功波 / 623+C 升龙 / 214+D 旋风腿）→ 下键
→ 取画面贴到屏幕 → 更新两个手柄的摇杆/按键灯 → 按 59.18fps 实时节拍等待。

用法:
    python scripts/arcade_kof97_fb.py              # 打开街机窗口，AI 打 CPU（CPU 按键不暴露，方向靠推断）
    python scripts/arcade_kof97_fb.py --p2-ai      # 2P 也由 AI 控制（KOF97FBBot(side=2)），两个 AI 对打，左右手柄都是真实按键
    python scripts/arcade_kof97_fb.py --frames 400 # 自测：跑 N 帧自动关闭并打印帧率
"""
from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
import time
import tkinter as tk
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_fighter.window_chrome import (  # noqa: E402
    client_size, embed_child_window, enable_drag, finalize_borderless, hwnd_of, make_borderless,
    minimize_window, move_child_window, set_owner_window, window_rect, work_area,
)
# 注意：Pillow / KOF97 内核 / HTTP AI 等重模块延迟到「正式对战」路径才导入（见 main 内），
# --standby 待机外壳只需要 tkinter，这样中间街机待机画面能更快出现。


def _human_input(keys: set[str], side: int) -> tuple[int, str]:
    """真人键盘 → (小键盘方向 1..9, A/B/C/D)。P1: WASD+J/K/L/U；P2: 方向键+1/2/3/4。"""
    if side == 1:
        kl, kr, ku, kd = "a", "d", "w", "s"
        btns = (("j", "A"), ("k", "B"), ("l", "C"), ("u", "D"))
    else:
        kl, kr, ku, kd = "left", "right", "up", "down"
        btns = (("1", "A"), ("2", "B"), ("3", "C"), ("4", "D"))
    l, r, u, d = kl in keys, kr in keys, ku in keys, kd in keys
    if d and l:
        dr = 1
    elif d and r:
        dr = 3
    elif d:
        dr = 2
    elif l:
        dr = 4
    elif r:
        dr = 6
    elif u and l:
        dr = 7
    elif u and r:
        dr = 9
    elif u:
        dr = 8
    else:
        dr = 5
    b = "".join(ch for key, ch in btns if key in keys)
    return dr, b

# --------------------------------------------------------------------------- 配色 & 布局常量
BG = "#08080f"
PANEL_BG = "#111827"
PANEL_BD = "#2b3a55"
NEON_C = "#22e3ff"
NEON_M = "#ff2ea6"
GOLD = "#ffe066"
TXT = "#dbe7ff"
DIM = "#5b6b85"

WIN_W, WIN_H = 680, 858
SCALE = 2
SCR_W, SCR_H = 304 * SCALE, 224 * SCALE       # 608 × 448
SCR_X, SCR_Y = 36, 104

DIR_VEC = {1: (-1, 1), 2: (0, 1), 3: (1, 1), 4: (-1, 0), 5: (0, 0),
           6: (1, 0), 7: (-1, -1), 8: (0, -1), 9: (1, -1)}
DIR_ARROW = {1: "↙", 2: "↓", 3: "↘", 4: "←", 5: "—", 6: "→", 7: "↖", 8: "↑", 9: "↗"}
BTN_ORDER = ["A", "B", "C", "D"]
BTN_ON = {"A": "#ff5c5c", "B": "#ffd166", "C": "#3fd8f0", "D": "#c77dff"}
BTN_OFF = {"A": "#4a1b1b", "B": "#4a3a18", "C": "#123e4a", "D": "#3a2450"}
BTN_SUB = {"A": "轻拳", "B": "轻脚", "C": "重拳", "D": "重脚"}


def rrect(cv: tk.Canvas, x0, y0, x1, y1, r, **kw):
    """圆角矩形（polygon + smooth）。"""
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


def tri(cv: tk.Canvas, cx, cy, ux, uy, size, fill):
    L = math.hypot(ux, uy) or 1.0
    ux, uy = ux / L, uy / L
    px, py = -uy, ux
    tip = (cx + ux * size, cy + uy * size)
    b1 = (cx - ux * size * 0.42 + px * size * 0.58, cy - uy * size * 0.42 + py * size * 0.58)
    b2 = (cx - ux * size * 0.42 - px * size * 0.58, cy - uy * size * 0.42 - py * size * 0.58)
    return cv.create_polygon(tip[0], tip[1], b1[0], b1[1], b2[0], b2[1], fill=fill, outline="")


class Pad:
    """一个手柄的绘制与按帧更新。"""

    def __init__(self, cv: tk.Canvas, x0, y0, w, h, title, subtitle, accent):
        self.cv = cv
        self.x0, self.y0, self.w, self.h = x0, y0, w, h
        # 面板
        rrect(cv, x0, y0, x0 + w, y0 + h, 14, fill="#0e1626", outline=PANEL_BD, width=2)
        cv.create_text(x0 + 16, y0 + 22, text=title, anchor="w", fill=accent,
                       font=("Microsoft YaHei", 15, "bold"))

        # ---- 摇杆
        self.jx, self.jy = x0 + 82, y0 + 122
        self.arrows: dict[tuple[int, int], int] = {}
        for d, (vx, vy) in DIR_VEC.items():
            if d == 5:
                continue
            ax, ay = vx * 64, vy * 64
            self.arrows[(vx, vy)] = tri(cv, self.jx + ax, self.jy + ay, vx, vy, 9, "#1e2b45")
        cv.create_oval(self.jx - 50, self.jy - 50, self.jx + 50, self.jy + 50,
                       fill="#131c2f", outline="#33456a", width=3)
        cv.create_oval(self.jx - 34, self.jy - 34, self.jx + 34, self.jy + 34,
                       fill="#0b1120", outline="#1c2a44", width=2)
        self.knob = cv.create_oval(self.jx - 24, self.jy - 24, self.jx + 24, self.jy + 24,
                                   fill="#3a6ea5", outline="#9ad7ff", width=3)

        # ---- 四个按键（A/B/C/D）
        bx0 = x0 + 156
        by = y0 + 92
        self.btns: dict[str, int] = {}
        self.btn_txt: dict[str, int] = {}
        self.btn_sub: dict[str, int] = {}
        for i, b in enumerate(BTN_ORDER):
            cx = bx0 + i * 40
            cy = by + (0 if i in (0, 3) else -4)
            self.btns[b] = cv.create_oval(cx - 18, cy - 18, cx + 18, cy + 18,
                                          fill=BTN_OFF[b], outline="#31425f", width=2)
            self.btn_txt[b] = cv.create_text(cx, cy, text=b, fill="#c8d6ee",
                                             font=("Arial", 13, "bold"))
            self.btn_sub[b] = cv.create_text(cx, y0 + 126, text=BTN_SUB[b], fill=DIM,
                                             font=("Microsoft YaHei", 8))

        # ---- 底部文字行：只保留当前动作/招式/状态（方向与 A/B/C/D 已由摇杆和按键灯实时表达，不再重复「输入：」）
        self.line_move = cv.create_text(x0 + 16, y0 + 210, text="—", anchor="w",
                                        fill=GOLD, font=("Microsoft YaHei", 12, "bold"))
        self.line_note = None
        self._last = (None, frozenset())
        self.set(5, "")

    def set(self, d: int, btns: str, note: str | None = None) -> None:
        ds = frozenset(btns)
        if (d, ds) == self._last:
            return
        prev_d, prev_ds = self._last
        cv = self.cv
        # 摇杆位置
        vx, vy = DIR_VEC.get(d, (0, 0))
        ox, oy = vx * 22, vy * 22
        cv.coords(self.knob, self.jx - 24 + ox, self.jy - 24 + oy, self.jx + 24 + ox, self.jy + 24 + oy)
        cv.itemconfigure(self.knob, fill="#5ab4ff" if (vx or vy) else "#3a6ea5")
        # 方向箭头高亮
        if d != prev_d:
            for key, item in self.arrows.items():
                cv.itemconfigure(item, fill=NEON_C if key == (vx, vy) and d != 5 else "#1e2b45")
        # 按键灯
        for b in BTN_ORDER:
            on = b in ds
            was = b in prev_ds
            if on != was:
                cv.itemconfigure(self.btns[b], fill=BTN_ON[b] if on else BTN_OFF[b],
                                 outline="#ffffff" if on else "#31425f",
                                 width=3 if on else 2)
        self._last = (d, ds)
        # line_note 行已移除（内置自适应规则/键盘提示等不再占用面板底部）


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--frames", type=int, default=0, help="自测：跑 N 帧后自动关闭")
    ap.add_argument("--p2-ai", action="store_true",
                    help="兼容旧参数：等价于 --p2-mode ai（两个 AI 对打）")
    ap.add_argument("--rom", default=None, help="KOF97 卡带 zip 路径（插卡加载，默认 roms/kof97.zip）")
    ap.add_argument("--p1-mode", choices=["ai", "cpu", "human"], default="ai",
                    help="1P：AI / CPU（本地规则引擎代打；KOF97 原生 CPU 只占 2P 位）/ 真人")
    ap.add_argument("--p2-mode", choices=["ai", "cpu", "human"], default=None,
                    help="2P：AI / 游戏内置 CPU / 真人（默认：--p2-ai 时为 ai，否则 cpu）")
    ap.add_argument("--p1-profile", default="adaptive", choices=["adaptive", "steady", "rush", "keepaway"],
                    help="内置规则 AI 已改为自适应（默认 adaptive）；steady/rush/keepaway 仅保留命令行兼容")
    ap.add_argument("--p2-profile", default="adaptive", choices=["adaptive", "steady", "rush", "keepaway"],
                    help="同 --p1-profile")
    ap.add_argument("--p1-ai-kind", choices=["builtin", "http"], default="builtin")
    ap.add_argument("--p2-ai-kind", choices=["builtin", "http"], default="builtin")
    ap.add_argument("--p1-url", default=""); ap.add_argument("--p1-key", default=""); ap.add_argument("--p1-model", default="")
    ap.add_argument("--p2-url", default=""); ap.add_argument("--p2-key", default=""); ap.add_argument("--p2-model", default="")
    ap.add_argument("--decide-every", type=int, default=20, help="HTTP AI 每多少帧问一次模型")
    ap.add_argument("--mute", action="store_true", help="关闭游戏声音（默认用 waveOut 实时播放内核 PCM 音频）")
    ap.add_argument("--volume", type=float, default=0.75, help="音量 0~1（默认 0.75）")
    ap.add_argument("--audio-port", type=int, default=0,
                    help="额外开一个本地 TCP 端口广播 PCM（s16le 立体声 47995Hz），供 record_arcade.py 给录屏配音")
    ap.add_argument("--owner-hwnd", type=int, default=0,
                    help="AI 擂台主窗口 HWND：街机窗口停靠在主窗口正中并随主窗口移动（0 为桌面居中）")
    ap.add_argument("--standby", action="store_true",
                    help="只显示街机待机外壳（不加载 ROM），等 AI 擂台窗口开打后由它替换为正式对战窗口")
    args = ap.parse_args()
    owner_hwnd = int(args.owner_hwnd or 0) if sys.platform == "win32" else 0
    p1_mode = args.p1_mode
    p2_mode = args.p2_mode or ("ai" if args.p2_ai else "cpu")
    for side, mode, kind, url, model in ((1, p1_mode, args.p1_ai_kind, args.p1_url, args.p1_model),
                                         (2, p2_mode, args.p2_ai_kind, args.p2_url, args.p2_model)):
        if mode == "ai" and kind == "http" and (not url.strip() or not model.strip()):
            raise SystemExit(f"[arcade] {side}P 选择 HTTP AI 时必须填写接口地址和已识别模型（--p{side}-url/--p{side}-model）")
    two_players = p2_mode != "cpu"

    def label(side: int) -> str:
        mode = p1_mode if side == 1 else p2_mode
        if mode == "cpu":
            return "CPU"
        if mode == "human":
            return "真人"
        kind = args.p1_ai_kind if side == 1 else args.p2_ai_kind
        if kind == "http":
            return "AI·" + (args.p1_model if side == 1 else args.p2_model)
        return "AI·KOF97FBBot（自适应）"

    root = tk.Tk()
    if args.standby:
        root.title("AI-FIGHTER · ARCADE — 待机中")
    else:
        root.title(f"AI-FIGHTER · ARCADE — 拳皇97 · {label(1)} vs {label(2)}")
    root.configure(bg=BG)
    root.resizable(False, False)
    make_borderless(root)
    cv = tk.Canvas(root, width=WIN_W, height=WIN_H, bg=BG, highlightthickness=0)
    cv.pack()

    # ---------------------------------------------------------------- 霓虹招牌
    rrect(cv, 16, 10, WIN_W - 16, 78, 14, fill="#140b26", outline="#3c1b63", width=2)
    for off, col in ((3, NEON_M), (-2, NEON_C)):
        cv.create_text(WIN_W // 2 + off, 43, text="AI-FIGHTER", fill=col,
                       font=("Arial Black", 27, "bold"))
    cv.create_text(WIN_W // 2, 41, text="AI-FIGHTER", fill=GOLD, font=("Arial Black", 27, "bold"))
    cv.create_text(WIN_W // 2, 68, text="★  KOF'97 · AI LIVE ARCADE  ★", fill="#9f8fd0",
                   font=("Arial", 8, "bold"))

    # 右上角「🏆 擂台」入口：打开 AI 擂台窗口（报名 AI / 模型识别 / Elo 排行榜 / 开循环赛）
    def open_arena() -> None:
        try:
            exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
            subprocess.Popen([str(exe) if exe.exists() else sys.executable, str(ROOT / "scripts" / "arena_ui.py")],
                             cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            pass

    arena_btn = tk.Button(root, text="AI 擂台", command=open_arena, bg="#2a1b4d", fg=GOLD,
                          activebackground="#3d2a6b", activeforeground="#ffffff", relief="flat", bd=0,
                          highlightthickness=0, font=("Microsoft YaHei", 9, "bold"), cursor="hand2",
                          padx=7, pady=2)
    # 右上角窗口三键（无系统标题栏，按钮并入霓虹招牌右侧；街机窗口固定尺寸，最大化键禁用）
    win_close: dict = {"fn": None}
    win_bar = tk.Frame(root, bg="#140b26")

    def _arcade_win_btn(text: str, cmd=None, danger: bool = False, disabled: bool = False) -> tk.Button:
        b = tk.Button(win_bar, text=text, command=cmd, bg="#140b26", fg="#a99bd6",
                      activebackground="#2a1b4d", activeforeground="#ffffff", relief="flat", bd=0,
                      highlightthickness=0, font=("Segoe UI Symbol", 10, "bold"), width=3, pady=1,
                      cursor="hand2" if not disabled else "arrow", state="disabled" if disabled else "normal",
                      disabledforeground="#4b4475")
        if not disabled:
            hb = "#8a2330" if danger else "#3d2a6b"
            b.bind("<Enter>", lambda e: b.configure(bg=hb, fg="#ffffff"))
            b.bind("<Leave>", lambda e: b.configure(bg="#140b26", fg="#a99bd6"))
        return b

    _arcade_win_btn("—", lambda: minimize_window(root)).pack(side="left")
    _arcade_win_btn("□", disabled=True).pack(side="left")
    _arcade_win_btn("✕", lambda: (win_close["fn"]() if win_close["fn"] else root.destroy()),
                    danger=True).pack(side="left")
    if not owner_hwnd:
        # 内嵌进 AI 擂台后由主窗口三键统一控制，这里不画 — □ ✕ 和「AI 擂台」入口；独立启动才保留
        cv.create_window(WIN_W - 30, 44, anchor="e", window=win_bar)
        if not args.standby:
            cv.create_window(WIN_W - 126, 44, anchor="e", window=arena_btn)
        enable_drag(root, [cv])

    # ---------------------------------------------------------------- 街机屏幕背框
    rrect(cv, 16, 86, WIN_W - 16, 578, 18, fill="#1b2233", outline="#3a4763", width=3)
    cv.create_rectangle(SCR_X - 2, SCR_Y - 2, SCR_X + SCR_W + 2, SCR_Y + SCR_H + 2,
                        outline="#000000", width=4)
    splash = cv.create_text(WIN_W // 2, SCR_Y + SCR_H // 2,
                            text="开机 → 双投币 → 选人 → 排序 → 开打 …（快进至 MEMBER SELECT 约 8 秒）",
                            fill="#9aa8c7", font=("Microsoft YaHei", 12))
    # 正式对战的底部两个手柄面板提前创建：开机快进 / 选人 / 排序 / 对战全程都保持显示，
    # 不会出现「进入游戏前底部操纵杆画面丢掉」的断层（待机模式由下面 standby 分支自绘一套待机手柄）。
    pad_l = pad_r = None
    if not args.standby:
        py = 590
        pad_l = Pad(cv, 16, py, 322, 250, "1P · " + label(1), "", NEON_C)
        if p2_mode == "ai":
            pad_r = Pad(cv, WIN_W - 16 - 322, py, 322, 250, "2P · " + label(2), "", "#ff9f43")
        elif p2_mode == "human":
            pad_r = Pad(cv, WIN_W - 16 - 322, py, 322, 250, "2P · 真人", "", "#ff9f43")
        else:
            pad_r = Pad(cv, WIN_W - 16 - 322, py, 322, 250, "2P · CPU", "", "#ff9f43")
        cv.itemconfigure(pad_l.line_move, text="赛前：开机 / 投币快进中…", fill="#9fb4d8")
        if p2_mode != "cpu":
            cv.itemconfigure(pad_r.line_move, text="赛前：开机 / 投币快进中…", fill="#9fb4d8")

    last_child_pos: list = [None]

    def _dock_target() -> tuple[int, int] | None:
        """内嵌时返回父窗口客户区内的居中坐标；独立启动返回工作区屏幕坐标。"""
        if owner_hwnd:
            cw, ch = client_size(owner_hwnd)
            if cw <= 0 or ch <= 0:
                return None
            return max(0, (cw - WIN_W) // 2), max(0, (ch - WIN_H) // 2)
        l, t, r, b = work_area()
        return (max(l, l + (r - l - WIN_W) // 2 - 4), max(t, t + (b - t - WIN_H) // 2))

    def place_window() -> None:
        """有主窗口时把街机窗口直接内嵌为 AI 擂台的子窗口；否则无边框窗口放工作区正中。"""
        root.update_idletasks()
        xy = _dock_target()
        if owner_hwnd:
            if xy is not None:
                embed_child_window(hwnd_of(root), owner_hwnd, xy[0], xy[1], WIN_W, WIN_H)
                last_child_pos[0] = xy
            return
        if xy is not None:
            root.geometry(f"+{xy[0]}+{xy[1]}")

    def track_owner() -> None:
        """主窗口缩放/最大化/还原时，重新计算父窗口客户区正中位置并移动子窗口。"""
        if owner_hwnd:
            try:
                xy = _dock_target()
                if xy is not None and xy != last_child_pos[0]:
                    move_child_window(hwnd_of(root), xy[0], xy[1], WIN_W, WIN_H)
                    last_child_pos[0] = xy
            except tk.TclError:
                return
        try:
            root.after(150, track_owner)
        except tk.TclError:
            pass

    if owner_hwnd:
        # 内嵌：不调用 finalize_borderless（避免 APPWINDOW/任务栏独立按钮），直接成为主窗口子窗口
        place_window()
        root.after(150, track_owner)
    else:
        place_window()
        finalize_borderless(root)
    if not args.standby:
        # 正式对战先完成内嵌再刷新首帧，避免独立顶层窗口闪一下再被吸进主界面
        try:
            root.update_idletasks()
            root.update()
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- 待机外壳模式
    # AI 擂台一启动就在中间停靠街机窗口：先显示待机画面和两个手柄面板；
    # 点「开始实时对战」时由 arena_ui 结束待机窗口并拉起带 --owner-hwnd 的对战窗口。
    if args.standby:
        cv.delete(splash)
        cv.create_rectangle(SCR_X, SCR_Y, SCR_X + SCR_W, SCR_Y + SCR_H, fill="#050510", outline="")
        cx, cy = SCR_X + SCR_W // 2, SCR_Y + SCR_H // 2
        rrect(cv, cx - 244, cy - 102, cx + 244, cy + 102, 14, fill="#0b1020", outline="#2e3f64", width=2)
        cv.create_text(cx, cy - 54, text="STANDBY", fill=NEON_C, font=("Arial Black", 27, "bold"))
        cv.create_text(cx, cy - 14, text="AI 擂台 · 街机待机中", fill=GOLD, font=("Microsoft YaHei", 16, "bold"))
        cv.create_text(cx, cy + 22, text="在左侧配置 1P / 2P 后，点击「开始实时对战」",
                       fill=TXT, font=("Microsoft YaHei", 11))
        blink = cv.create_text(cx, cy + 56, text="● READY", fill="#5ce69a",
                               font=("Consolas", 11, "bold"))
        cv.create_text(cx, cy + 146, text="KOF'97 · THE KING OF FIGHTERS · AI-FIGHTER ARCADE",
                       fill="#6c7ea0", font=("Consolas", 9, "bold"))
        pad_l = Pad(cv, 16, 590, 322, 250, "1P · 待机中", "", NEON_C)
        cv.itemconfigure(pad_l.line_move, text="")
        pad_r = Pad(cv, WIN_W - 16 - 322, 590, 322, 250, "2P · 待机中", "", "#ff9f43")
        cv.itemconfigure(pad_r.line_move, text="")

        def _pulse(i: list[int] = [0]) -> None:
            try:
                if not root.winfo_exists():
                    return
                i[0] = (i[0] + 1) % 3
                cv.itemconfigure(blink, fill=("#5ce69a", "#22e3ff", "#ffe066")[i[0]])
                root.after(650, _pulse)
            except tk.TclError:
                pass

        _pulse()
        try:
            root.lift()
        except tk.TclError:
            pass
        root.mainloop()
        return

    # 正式对战路径才导入重模块（Pillow / FBNeo KOF97 内核 / HTTP AI），待机外壳跳过它们以加快启动
    from PIL import Image, ImageTk  # noqa: F401
    from ai_fighter.kof97_fb import (  # noqa: F401
        GROUND_Y, HP_MAX, PROFILES, KOF97FBEnv, KOF97FBBot, KOF97PreMatch,
        plan_from, plan_order_names,
    )
    from ai_fighter.arena import HttpChatPlayer, PlayerUnavailable, choose_http_plan  # noqa: F401

    env = KOF97FBEnv(rom_path=args.rom) if args.rom else KOF97FBEnv()
    # ---------------------------------------------------------------- 声音：FBNeo 内核 PCM → Windows waveOut
    # 先开输出和广播端口（在快进之前），这样录屏脚本街机一启动就能连上 127.0.0.1:<port>
    core = env.env.core
    player = None
    audio_bcast = None
    if not args.mute or args.audio_port:
        core.collect_audio = True
    if not args.mute:
        try:
            from ai_fighter.winaudio import WaveOutPlayer
            player = WaveOutPlayer(core.sample_rate, chunk_frames=1024, nbuf=4)
            if player.ok:
                player.set_volume(args.volume)
                print(f"[arcade] 音频：内核 {core.sample_rate:.1f}Hz s16le 立体声 → waveOut 已打开（音量 {args.volume:.2f}）",
                      flush=True)
            else:
                print(f"[arcade] 音频不可用：{player.error}（游戏照常运行，只是没声音）", flush=True)
                player = None
        except Exception as e:  # 播放器异常不能拖垮街机窗口
            print(f"[arcade] 音频初始化失败：{e}", flush=True)
            player = None
    if args.audio_port:
        try:
            from ai_fighter.audiocast import PcmBroadcaster
            audio_bcast = PcmBroadcaster(args.audio_port)
            print(f"[arcade] 音频广播：127.0.0.1:{args.audio_port}（给录屏配声用）", flush=True)
        except Exception as e:
            print(f"[arcade] 音频广播失败：{e}", flush=True)
            audio_bcast = None

    # ---------------------------------------------------------------- 开局方案：
    # 非 CPU 组合都走真实双人投币入局（AI 侧由 KOF97FBBot/HttpChatPlayer 实际控，真人开打后接管键盘）；
    # 2P=CPU 时走单人模式（1P 对游戏内置 CPU）。选人/排序阶段在窗口主循环里逐帧实时驱动、手柄逐帧亮键。
    def choose_plan(side: int, taken=None) -> dict:
        """AI 自己定选人/排序：内置自适应随机自选队伍；HTTP 模型赛前亲自选 3 人并排顺序；其余走随机自选。"""
        mode = p1_mode if side == 1 else p2_mode
        kind = args.p1_ai_kind if side == 1 else args.p2_ai_kind
        if mode == "ai" and kind == "http":
            url = args.p1_url if side == 1 else args.p2_url
            key = args.p1_key if side == 1 else args.p2_key
            model = args.p1_model if side == 1 else args.p2_model
            plan = choose_http_plan(url, key or None, model, taken=taken)
            src = "模型自选" if plan.get("source") == "ai" else f"回退({plan.get('error', '')})"
            print(f"[arcade] {side}P {model} 赛前自由选人（{src}）：{plan['team_name']} → "
                  f"{' / '.join(plan_order_names(plan))}", flush=True)
            return plan
        plan = plan_from("adaptive", taken=taken)
        if mode == "ai":
            print(f"[arcade] {side}P 内置自适应 AI 自己选队：{plan['team_name']} → "
                  f"{' / '.join(plan_order_names(plan))}", flush=True)
        return plan

    try:
        cv.itemconfigure(splash, text="赛前：AI 正在自己选人 / 排序 …")
        if pad_l is not None:
            cv.itemconfigure(pad_l.line_move, text="赛前：AI 正在自己选人 / 排序…", fill=GOLD)
        if pad_r is not None and p2_mode != "cpu":
            cv.itemconfigure(pad_r.line_move, text="赛前：AI 正在自己选人 / 排序…", fill=GOLD)
        root.update()
    except tk.TclError:
        pass
    p1_plan = choose_plan(1)
    p2_plan = choose_plan(2, taken=p1_plan["picks"])
    pre = KOF97PreMatch(env, two_players=two_players, p1_plan=p1_plan, p2_plan=p2_plan)
    t0 = time.time()
    # 开机 2700 帧 + 投币/模式选择画面都是黑屏菜单，无头快进到 MEMBER SELECT，再实时展示选人/排序
    _k = 0
    while not pre.done and pre.phase != "select":
        pre.step()
        _k += 1
        if _k % 600 == 0:      # 快进期间继续刷 Tk，避免窗口“未响应”
            try:
                root.update()
            except tk.TclError:
                break
    if core.collect_audio:
        core.take_audio()      # 丢掉快进期间累计的菜单音频，别在选人/开打时突然炸出来
    print(f"[arcade] 快进到 {pre.phase}（{time.time() - t0:.1f}s）  "
          f"1P={p1_plan['team_name']} {'→'.join(plan_order_names(p1_plan))} | "
          f"2P={(p2_plan['team_name'] + ' ' + '→'.join(plan_order_names(p2_plan))) if two_players else 'CPU'}",
          flush=True)
    fps = float(core.av_info.timing.fps)
    period = 1.0 / (fps * args.speed)
    f0 = env.env.frame
    scr_w, scr_h = f0.width * SCALE, f0.height * SCALE
    cv.delete(splash)
    place_window()
    if not owner_hwnd:
        # 独立启动才把街机窗口抬到最前；内嵌子窗口由主窗口统一管理
        try:
            root.attributes("-topmost", True)
            root.update()
            root.attributes("-topmost", False)
            root.lift()
            root.focus_force()
        except tk.TclError:
            pass
    else:
        try:
            root.update_idletasks()
            root.update()
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- 屏幕画面（用独立 Label 显示，比 Canvas 图元快 ~5ms/帧）
    disp: dict = {"ph": None, "img": None}
    screen_label = tk.Label(root, bg="black", bd=0, highlightthickness=0)
    disp["img"] = cv.create_window(SCR_X, SCR_Y, anchor="nw", window=screen_label)

    def draw_screen() -> None:
        arr = env.env.frame.to_rgb()
        im = Image.fromarray(arr)
        if (im.width, im.height) != (scr_w, scr_h):
            im = im.resize((scr_w, scr_h), Image.NEAREST)
        if disp["ph"] is None:
            disp["ph"] = ImageTk.PhotoImage(im)
            screen_label.configure(image=disp["ph"])
        else:
            disp["ph"].paste(im)

    # 文字缓存：内容没变就不刷 Canvas 文本（避免每帧触发重绘）
    txt_cache: dict = {}

    def set_text(item: int, text: str, color: str | None = None) -> None:
        key = (text, color)
        if txt_cache.get(item) == key:
            return
        txt_cache[item] = key
        if color is None:
            cv.itemconfigure(item, text=text)
        else:
            cv.itemconfigure(item, text=text, fill=color)

    # ---------------------------------------------------------------- 主循环
    keys_down: set[str] = set()

    def on_key_press(e) -> None:
        keys_down.add(e.keysym.lower())

    def on_key_release(e) -> None:
        keys_down.discard(e.keysym.lower())

    if p1_mode == "human" or p2_mode == "human":
        root.bind_all("<KeyPress>", on_key_press)
        root.bind_all("<KeyRelease>", on_key_release)

    def make_ai(side: int):
        mode = p1_mode if side == 1 else p2_mode
        # 1P 选 CPU：KOF97 原生 CPU 固定在 2P 位，1P 用本地规则引擎（steady 档）代打；
        # 2P 选 CPU 仍走游戏内置 CPU（不构造 bot，主循环用单人模式 env.step 不送 P2 键）。
        if side == 1 and mode == "cpu":
            return KOF97FBBot(env, side=1, profile="adaptive")
        if mode != "ai":
            return None
        kind = args.p1_ai_kind if side == 1 else args.p2_ai_kind
        if kind == "builtin":
            prof = args.p1_profile if side == 1 else args.p2_profile
            return KOF97FBBot(env, side=side, profile=prof if prof in PROFILES else "adaptive")
        url = args.p1_url if side == 1 else args.p2_url
        key = args.p1_key if side == 1 else args.p2_key
        model = args.p1_model if side == 1 else args.p2_model
        return HttpChatPlayer(side, url, key, model, decide_every=args.decide_every)

    def ai_step(player, o: dict, side: int) -> tuple[int, str, str]:
        """让 AI 出一帧输入；HTTP 失败不拖垮窗口，返回说明文字。"""
        if isinstance(player, HttpChatPlayer):
            try:
                d, b = player.act(o)
                note = f"模型决策：{getattr(player, 'last_action', '') or '—'}"
                return d, b, note
            except PlayerUnavailable as e:
                return 5, "", f"HTTP 模型不可用：{str(e)[:28]}"
            except Exception as e:
                return 5, "", f"AI 异常：{str(e)[:28]}"
        d, b = player.next_input(o)
        if getattr(player, "adaptive", False) and getattr(player, "style_announce", "") \
                and (player.t - player.style_announce_t) <= 90:
            note = f"自选打法：{player.style_announce}"
        elif getattr(player, "announce", "") and (player.t - player.announce_t) <= 90:
            note = f"出招：{player.announce}"
        else:
            note = "招式：普通技（拳脚）"
        return d, b, note

    def reset_live_players(o: dict) -> None:
        for pl in (bot, bot2):
            if pl is None:
                continue
            try:
                pl.reset(o)
            except Exception:
                pass

    bot = make_ai(1)
    bot2 = make_ai(2)
    closed = {"v": False}
    st_d = {"live": False, "next": time.perf_counter(), "n": 0, "t_start": time.perf_counter(),
            "prev_p2x": None, "cpu_dir": 5, "cpu_note_until": -1, "prev_p1_hp": HP_MAX, "prev_p2_hp": HP_MAX}
    clock = {"frame": 0}

    def on_close() -> None:
        closed["v"] = True
        if player is not None:
            try:
                player.close()
            except Exception:
                pass
        if audio_bcast is not None:
            try:
                audio_bcast.close()
            except Exception:
                pass
        try:
            env.close()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass

    win_close["fn"] = on_close
    root.protocol("WM_DELETE_WINDOW", on_close)

    def cpu_direction(o: dict) -> int:
        px, pyy = o["p2_x"], o["p2_y"]
        prev = st_d["prev_p2x"]
        st_d["prev_p2x"] = px
        if prev is None:
            return 5
        vx = px - prev
        side = 1 if vx > 1.0 else (-1 if vx < -1.0 else 0)
        up = pyy < GROUND_Y - 2
        if up:
            return {1: 9, -1: 7, 0: 8}[side]
        return {1: 6, -1: 4, 0: 5}[side]

    work = 0.0
    st_d["next"] = time.perf_counter()
    while not closed["v"]:
        tw = time.perf_counter()
        clock["frame"] += 1
        f = clock["frame"]

        if pre is not None and not pre.done:
            # ---------------- 开局阶段（MEMBER SELECT / ORDER SELECT / VS）：逐帧实时驱动 + 手柄亮键
            info = pre.step()
            d1, b1, n1 = info["p1"]["d"], info["p1"]["b"], info["p1"]["note"]
            d2, b2, n2 = info["p2"]["d"], info["p2"]["b"], info["p2"]["note"]
            pad_l.set(d1, b1)
            set_text(pad_l.line_move, n1, GOLD if b1 else "#9fb4d8")
            if two_players:
                pad_r.set(d2, b2)
                set_text(pad_r.line_move, n2, GOLD if b2 else "#9fb4d8")
            else:
                pad_r.set(5, "")
                set_text(pad_r.line_move, n2, "#9fb4d8")
            if pre.done:
                print(f"[arcade] 开局完成：{pre.status}（{time.time() - t0:.1f}s）  "
                      f"1P={p1_plan['team_name']} {'→'.join(plan_order_names(p1_plan))} | "
                      f"2P={p2_plan['team_name'] + ' ' + '→'.join(plan_order_names(p2_plan)) if two_players else 'CPU'}",
                      flush=True)
                if pre.status != "fighting":
                    print("[arcade] 警告：开局流程未正常进入对战（超时）", flush=True)
                pre = None
                st_d["live"] = False
        else:
            o = env.obs()
            rs = env.round_state(o)

            if rs == "fighting":
                st_d["stall"] = 0
                live = st_d["live"] or o["timer"] != 60
                if not live:
                    # 开场定格 / READY：倒计时未动，双方待机不发招（避免输入被冻结期吃掉）
                    env.step(5, "", 1)
                    pad_l.set(5, "")
                    set_text(pad_l.line_move, "开场待机…", "#9fb4d8")
                    if p2_mode == "cpu":
                        pad_r.set(cpu_direction(o), "")
                        set_text(pad_r.line_move, "—", "#9fb4d8")
                    else:
                        pad_r.set(5, "")
                        set_text(pad_r.line_move, "开场待机…", "#9fb4d8")
                else:
                    if not st_d["live"]:
                        st_d["live"] = True
                        reset_live_players(o)
                        st_d["prev_p1_hp"] = o["p1_hp"]
                    # ---- 1P 输入
                    if p1_mode == "human":
                        d, b = _human_input(keys_down, 1)
                        n1 = "真人操控中" if (d != 5 or b) else "真人就位（WASD + J/K/L/U）"
                    else:
                        d, b, n1 = ai_step(bot, o, 1)
                    # ---- 2P 输入
                    if p2_mode == "human":
                        d2, b2 = _human_input(keys_down, 2)
                        n2 = "真人操控中" if (d2 != 5 or b2) else "真人就位（方向键 + 1/2/3/4）"
                        env.step(d, b, 1, p2=(d2, b2))
                    elif p2_mode == "ai":
                        d2, b2, n2 = ai_step(bot2, o, 2)
                        env.step(d, b, 1, p2=(d2, b2))
                    else:
                        env.step(d, b, 1)

                    # --- 1P 手柄：本帧实际按下的方向 + 按键
                    pad_l.set(d, b)
                    set_text(pad_l.line_move, n1, GOLD if (b or n1.startswith("出招")) else "#9fb4d8")

                    # --- 2P 手柄 / 提示
                    if p2_mode == "ai":
                        pad_r.set(d2, b2)
                        set_text(pad_r.line_move, n2, GOLD if (b2 or n2.startswith("出招")) else "#9fb4d8")
                    elif p2_mode == "human":
                        pad_r.set(d2, b2)
                        set_text(pad_r.line_move, n2, GOLD if (d2 != 5 or b2) else "#9fb4d8")
                    else:
                        # --- CPU 手柄：方向推断 + 命中提示（AI/真人掉血 = CPU 打中）
                        cd = cpu_direction(o)
                        if o["p1_hp"] < st_d["prev_p1_hp"] and o["p1_hp"] <= HP_MAX:
                            st_d["cpu_note_until"] = f + 50
                            set_text(pad_r.line_move, "命中！被 CPU 击中", "#ff6b6b")
                        elif f == st_d["cpu_note_until"]:
                            set_text(pad_r.line_move, "—", GOLD)
                        pad_r.set(cd, "")
                        st_d["prev_p1_hp"] = o["p1_hp"]
            else:
                if st_d["live"]:
                    st_d["live"] = False
                    st_d["stall"] = 0
                    print(f"[arcade] round over @f={f}  P1={o['p1_hp']} P2={o['p2_hp']}", flush=True)
                st_d["stall"] = st_d.get("stall", 0) + 1
                if st_d["stall"] >= 1500:
                    # 整场 3v3 打完（卡在 CHARACTERS RANKING / 演示循环）→ 重置机台，重新投币选人开打
                    print(f"[arcade] 已 {st_d['stall']} 帧未进下一回合（整场结束）→ 重置机台，重新双人入局", flush=True)
                    set_text(pad_l.line_move, "本场结束，机台重置中…", GOLD)
                    set_text(pad_r.line_move, "本场结束，机台重置中…", GOLD)
                    try:
                        root.update()
                    except tk.TclError:
                        pass
                    env.env.reset()
                    if core.collect_audio:
                        core.take_audio()
                    # 新一场：AI 重新自己选人/排序（HTTP 模型会再次收到名单自己选）
                    set_text(pad_l.line_move, "新一场：AI 正在自己选人/排序…", GOLD)
                    set_text(pad_r.line_move, "新一场：AI 正在自己选人/排序…", GOLD)
                    try:
                        root.update()
                    except tk.TclError:
                        pass
                    p1_plan = choose_plan(1)
                    p2_plan = choose_plan(2, taken=p1_plan["picks"])
                    pre = KOF97PreMatch(env, two_players=two_players, p1_plan=p1_plan, p2_plan=p2_plan)
                    kk = 0
                    while not pre.done and pre.phase != "select" and kk < 6000:
                        pre.step()
                        kk += 1
                        if kk % 600 == 0:
                            try:
                                root.update()
                            except tk.TclError:
                                break
                    if core.collect_audio:
                        core.take_audio()
                    bot = make_ai(1)
                    bot2 = make_ai(2)
                    st_d["stall"] = 0
                    st_d["live"] = False
                    st_d["prev_p1_hp"] = HP_MAX
                    st_d["prev_p2_hp"] = HP_MAX
                    print(f"[arcade] 机台已重置，快进到 {pre.phase}，重新选人/排序", flush=True)
                else:
                    env.step(5, "", 1)
                    pad_l.set(5, "")
                    set_text(pad_l.line_move, "回合结束，等待下一回合…", "#9fb4d8")
                    pad_r.set(5, "")
                    set_text(pad_r.line_move, "回合结束，等待下一回合…" if p2_mode != "cpu" else "—", "#9fb4d8")

        # 音频：把本帧内核混出的 PCM 喂给声卡/广播（采集开着才取，避免无谓拷贝）
        if core.collect_audio:
            pcm = core.take_audio()
            if pcm:
                if player is not None and player.ok:
                    player.write(pcm)
                if audio_bcast is not None:
                    audio_bcast.push(pcm)
                if player is not None and not player.ok and player.error:
                    # 输出设备中途失效（拔出/被独占）：记一次日志后静默
                    print(f"[arcade] 音频输出中断：{player.error}（改为无声继续）", flush=True)
                    player.error = ""

        draw_screen()
        st_d["n"] += 1
        work += time.perf_counter() - tw
        if args.frames and st_d["n"] >= args.frames:
            el = time.perf_counter() - st_d["t_start"]
            print(f"[arcade] 自测：{st_d['n']} 帧 / {el:.2f}s = {st_d['n'] / el:.1f} fps"
                  f"（目标 {fps:.2f} fps，平均每帧处理 {work / st_d['n'] * 1000:.1f}ms，"
                  f"等待/刷新 {st_d.get('upd', 0) / st_d['n'] * 1000:.1f}ms）", flush=True)
            on_close()
            break

        st_d["next"] += period
        t_upd0 = time.perf_counter()
        while not closed["v"]:
            try:
                root.update()
            except tk.TclError:
                closed["v"] = True
                break
            if time.perf_counter() - t_upd0 > 0.2:   # 一次 update 别超过 0.2s（防拖动窗口卡死）
                break
            remaining = st_d["next"] - time.perf_counter()
            if remaining <= 0:
                break
            if remaining > 0.002:
                time.sleep(remaining - 0.0012)
        st_d["upd"] = st_d.get("upd", 0.0) + (time.perf_counter() - t_upd0)
        if time.perf_counter() - st_d["next"] > 0.25:
            st_d["next"] = time.perf_counter()


if __name__ == "__main__":
    main()