"""通用卡带运行窗口：加载没有专属 AI 适配器的 ROM（FBNeo 街机 .zip / NES .nes）。

- 卡带来自 ai_fighter.cartridge 的卡带架（项目 roms/ 或用户“插入”的外部 ROM）；
- 键盘：1P = W A S D + J(拳) K(脚) L(重拳) U(重脚)，Enter=START，Backspace=SELECT/投币；
        2P（真人）= 方向键 + 1/2/3/4；
- Super Tilt Bro 会自动快进到对战开局；其他 FBNeo 街机 ROM 从开机画面开始，按 Enter / Backspace 投币开始；
- 这里只做“能加载、能玩、能切卡”的通用运行；AI 适配器仅拳皇97 已实现（KOF98 等需要另写 RAM/AI 适配）。
"""
from __future__ import annotations

import argparse
import sys
import time
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageTk  # noqa: E402

from ai_fighter.cartridge import (  # noqa: E402
    GenericCartridgeEnv, active_cartridge, get_cartridge,
)
from ai_fighter.neogeo import pad_mask  # noqa: E402
from ai_fighter.stb import STBEnv  # noqa: E402

BG = "#090612"
PANEL = "#14102a"
PANEL_BD = "#3c1b63"
GOLD = "#ffd166"
NEON_C = "#3fd8f0"
DIM = "#8a86a8"
TXT = "#e8e6f5"


def _rrect(cv: tk.Canvas, x0, y0, x1, y1, r, **kw):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


def _direction(keys: set[str], left: str, right: str, up: str, down: str) -> int:
    l, r, u, d = left in keys, right in keys, up in keys, down in keys
    if d and l:
        return 1
    if d and r:
        return 3
    if d:
        return 2
    if l:
        return 4
    if r:
        return 6
    if u and l:
        return 7
    if u and r:
        return 9
    if u:
        return 8
    return 5


def _p1_mask(keys: set[str]) -> int:
    d = _direction(keys, "a", "d", "w", "s")
    b = "".join(ch for k, ch in (("j", "A"), ("k", "B"), ("l", "C"), ("u", "D")) if k in keys)
    return pad_mask(d, b, start="return" in keys or "enter" in keys, coin="backspace" in keys)


def _p2_mask(keys: set[str]) -> int:
    d = _direction(keys, "left", "right", "up", "down")
    b = "".join(ch for k, ch in (("1", "A"), ("2", "B"), ("3", "C"), ("4", "D")) if k in keys)
    return pad_mask(d, b)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cartridge", default=None, help="卡带 id；省略时用当前插在机台上的卡带")
    ap.add_argument("--p2-mode", choices=["cpu", "human"], default=None, help="2P 仅真人与 CPU（不送 2P 输入）")
    ap.add_argument("--frames", type=int, default=0, help="自测：跑 N 帧后自动关闭")
    args = ap.parse_args()

    cart = get_cartridge(args.cartridge) if args.cartridge else active_cartridge()
    if not cart:
        raise SystemExit("卡带架是空的：请先把 ROM 放进 roms/ 或在 AI 擂台里插卡")
    if not cart.get("can_load", True):
        raise SystemExit(cart.get("load_note") or "卡带无法加载")
    p2_mode = args.p2_mode or ("human" if cart["adapter"] == "stb" else "cpu")

    root = tk.Tk()
    root.title(f"AI-FIGHTER · 卡带 — {cart['title']}（{cart['adapter_label']}）")
    root.configure(bg=BG)
    root.resizable(False, False)

    scr_w, scr_h = 608, 448
    win_w = max(680, scr_w + 40)
    win_h = 60 + scr_h + 118
    cv = tk.Canvas(root, width=win_w, height=win_h, bg=BG, highlightthickness=0)
    cv.pack()

    _rrect(cv, 12, 10, win_w - 12, 56, 12, fill=PANEL, outline=PANEL_BD, width=2)
    cv.create_text(win_w // 2, 27, text=cart["title"], fill=GOLD, font=("Microsoft YaHei", 13, "bold"))
    cv.create_text(win_w // 2, 45, text=f"{cart['system_name']}  ·  {cart['adapter_label']}  ·  {cart['filename']}",
                   fill=DIM, font=("Microsoft YaHei", 8))

    _rrect(cv, 14, 62, win_w - 14, 62 + scr_h + 8, 12, fill="#1b2233", outline="#3a4763", width=2)
    scr_x, scr_y = (win_w - scr_w) // 2, 66
    splash = cv.create_text(win_w // 2, 66 + scr_h // 2, text="卡带读取中…", fill="#9aa8c7",
                            font=("Microsoft YaHei", 12))
    root.update_idletasks()
    root.update()

    # 2P 模式只决定键盘/无输入；CPU 表示不向 2P 口送键，由 ROM 自己的 AI 控制对手
    stb_mode = cart["adapter"] == "stb"
    env = None
    if stb_mode:
        try:
            env = STBEnv(rom_path=cart["path"])
            env.boot()
            core = env.core
        except Exception as e:
            cv.itemconfigure(splash, text=f"卡带加载失败：{e}")
            root.update()
            root.after(1800, root.destroy)
            root.mainloop()
            return
    else:
        try:
            genv = GenericCartridgeEnv(cart)
        except Exception as e:
            cv.itemconfigure(splash, text=f"卡带加载失败：{e}")
            root.update()
            root.after(1800, root.destroy)
            root.mainloop()
            return
        core = genv.core

    fps = float(core.av_info.timing.fps or 60.0)
    period = 1.0 / fps
    f0 = core.frame
    if (f0.width, f0.height) != (scr_w, scr_h):
        # 按原始比例缩放到屏幕框内（保持像素风，最近邻）
        k = min(scr_w / f0.width, scr_h / f0.height)
        scr_w, scr_h = int(f0.width * k), int(f0.height * k)
        scr_x, scr_y = (win_w - scr_w) // 2, 66 + (448 - scr_h) // 2
    cv.delete(splash)

    disp: dict = {"ph": None}
    screen_label = tk.Label(root, bg="black", bd=0, highlightthickness=0)
    cv.create_window(scr_x, scr_y, anchor="nw", window=screen_label)

    # 手柄说明条
    y_hint = 66 + 448 + 20
    hints = [
        "1P 真人：W A S D 移动 · J 轻拳 / K 轻脚 / L 重拳 / U 重脚  ·  Enter 开始 · Backspace 投币/选择",
        "2P 真人：方向键移动 · 1 轻拳 / 2 轻脚 / 3 重拳 / 4 重脚" if p2_mode == "human"
        else "2P：CPU（不向 2P 手柄送键，对手由 ROM 自己控制）",
    ]
    cv.create_text(win_w // 2, y_hint, text=hints[0], fill=TXT, font=("Microsoft YaHei", 9))
    cv.create_text(win_w // 2, y_hint + 20, text=hints[1], fill=DIM, font=("Microsoft YaHei", 9))
    if stb_mode:
        cv.create_text(win_w // 2, y_hint + 40, text="Super Tilt Bro：已自动进入 LOCAL 对战开局 · J=挥击(B) K=攻击(A) · 1P 键盘操控",
                       fill=NEON_C, font=("Microsoft YaHei", 8))
    else:
        cv.create_text(win_w // 2, y_hint + 40, text="通用运行（无 AI 适配器）：如画面停在开机/投币画面，请按 Enter 开始",
                       fill=NEON_C, font=("Microsoft YaHei", 8))

    for x0, col, title in ((16, NEON_C, "1P"), (win_w // 2 + 4, "#ff9f43", "2P")):
        w = win_w // 2 - 20
        _rrect(cv, x0, y_hint + 54, x0 + w, y_hint + 98, 10, fill="#0e1626", outline="#2b3a55", width=1)
        cv.create_text(x0 + 12, y_hint + 66, anchor="w", text=f"{title} · {'真人' if title == '1P' or p2_mode == 'human' else 'CPU'}",
                       fill=col, font=("Microsoft YaHei", 9, "bold"))

    keys_down: set[str] = set()

    def on_press(e) -> None:
        keys_down.add(e.keysym.lower())

    def on_release(e) -> None:
        keys_down.discard(e.keysym.lower())

    root.bind_all("<KeyPress>", on_press)
    root.bind_all("<KeyRelease>", on_release)
    try:
        root.attributes("-topmost", True)
        root.update()
        root.attributes("-topmost", False)
        root.lift()
        root.focus_force()
    except tk.TclError:
        pass

    def draw() -> None:
        arr = core.frame.to_rgb()
        im = Image.fromarray(arr)
        if (im.width, im.height) != (scr_w, scr_h):
            im = im.resize((scr_w, scr_h), Image.NEAREST)
        if disp["ph"] is None:
            disp["ph"] = ImageTk.PhotoImage(im)
            screen_label.configure(image=disp["ph"])
        else:
            disp["ph"].paste(im)

    closed = {"v": False}

    def on_close() -> None:
        closed["v"] = True
        try:
            if stb_mode:
                env.close()
            else:
                genv.close()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass

    root.protocol("WM_DELETE_WINDOW", on_close)

    n = 0
    t_start = time.perf_counter()
    next_t = time.perf_counter()
    while not closed["v"]:
        m1 = _p1_mask(keys_down)
        m2 = _p2_mask(keys_down) if p2_mode == "human" else 0
        try:
            if stb_mode:
                env.step_raw(m1, m2, 1)
            else:
                genv.step(m1, m2, 1)
        except Exception as e:
            print(f"[cartridge] 运行异常：{e}", flush=True)
            break
        draw()
        n += 1
        if args.frames and n >= args.frames:
            el = time.perf_counter() - t_start
            print(f"[cartridge] 自测 {cart['id']}：{n} 帧 / {el:.2f}s = {n / el:.1f} fps", flush=True)
            on_close()
            break
        next_t += period
        while not closed["v"]:
            try:
                root.update()
            except tk.TclError:
                closed["v"] = True
                break
            rem = next_t - time.perf_counter()
            if rem <= 0:
                break
            time.sleep(min(rem, 0.004))
        if time.perf_counter() - next_t > 0.3:
            next_t = time.perf_counter()

    if not closed["v"]:
        on_close()


if __name__ == "__main__":
    main()