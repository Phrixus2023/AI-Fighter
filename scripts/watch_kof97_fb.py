"""实时观看：FBNeo 无头内核跑 KOF97 + 帧级 AI，tkinter 窗口按原生 59.18fps 实时显示。

和 --gif（事后剪集锦）不同，这里是真的「边打边看」：每帧 读 RAM → AI 决策 → 下键 → 出画面，
窗口按实机速度刷新，电脑对手（CPU）由游戏本体驱动，AI 打的是 1P。

用法:
    python scripts/watch_kof97_fb.py              # 打开窗口，AI 一直打下去（关窗即停）
    python scripts/watch_kof97_fb.py --scale 3    # 放大 3 倍（912×672）
    python scripts/watch_kof97_fb.py --frames 300 # 自测：跑 300 帧自动关闭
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

from ai_fighter.kof97_fb import HP_MAX, KOF97FBEnv, KOF97FBBot  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=int, default=2, help="窗口放大倍数（1=304×224 原生）")
    ap.add_argument("--speed", type=float, default=1.0, help="播放速度倍率，1.0=实机实时")
    ap.add_argument("--fps", type=float, default=None, help="覆盖原生帧率（默认取内核 av_info）")
    ap.add_argument("--frames", type=int, default=0, help="自测：跑 N 帧后自动关闭")
    args = ap.parse_args()

    # ---------------------------------------------------------------- 1. 开场窗口（开机过程中先显示提示）
    root = tk.Tk()
    root.title("AI-Fighter · 拳皇97 · 帧级 AI 实时对战")
    root.configure(bg="black")
    root.resizable(False, False)
    splash = tk.Label(root, text="AI-Fighter · KOF97\n开机 → 投币 → 选人 → 开打 …（约 12 秒）",
                      fg="#dddddd", bg="black", font=("Microsoft YaHei", 14), padx=28, pady=36)
    splash.pack()
    root.update_idletasks()
    root.update()

    def center() -> None:
        root.update_idletasks()
        w, h = root.winfo_width(), root.winfo_height()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"+{(sw - w) // 2}+{max(0, (sh - h) // 2 - 30)}")

    center()

    env = KOF97FBEnv()
    t0 = time.time()
    st = env.boot_to_match()
    print(f"[watch] boot_to_match: {st}  ({time.time() - t0:.1f}s)", flush=True)

    # ---------------------------------------------------------------- 2. 换成游戏画面
    fps = args.fps or float(env.env.core.av_info.timing.fps)
    period = 1.0 / (fps * args.speed)
    f0 = env.env.frame
    W, H = f0.width, f0.height
    size = (W * args.scale, H * args.scale)

    splash.pack_forget()
    label = tk.Label(root, bg="black", bd=0)
    label.pack()
    center()
    root.lift()
    root.focus_force()

    bot = KOF97FBBot(env)
    closed = {"v": False}
    st_d = {
        "in_fight": False, "photo": None, "next": time.perf_counter(),
        "n": 0, "shown": 0, "k": 0, "t_start": time.perf_counter(),
        "kills": [0, 0],  # [AI(1P) 胜, CPU(2P) 胜]
    }

    def on_close() -> None:
        closed["v"] = True
        try:
            env.close()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass

    root.protocol("WM_DELETE_WINDOW", on_close)

    disp = {"ph": None}

    def render(o: dict, rs: str) -> None:
        arr = env.env.frame.to_rgb()
        im = Image.fromarray(arr)
        if args.scale != 1:
            im = im.resize(size, Image.NEAREST)
        # 复用同一个 Tk 图（每帧 paste 比每帧新建 PhotoImage 省 ~3ms，才塞得进 16.9ms 实时预算）
        if disp["ph"] is None:
            disp["ph"] = ImageTk.PhotoImage(im)
            label.configure(image=disp["ph"])
        else:
            disp["ph"].paste(im)
        st_d["shown"] += 1
        st_d["k"] += 1
        # 标题栏每 6 帧刷一次：实时血量 + 计时 + 比分
        if st_d["k"] % 6 == 0:
            if rs == "fighting":
                root.title(f"AI-Fighter · 拳皇97 实时  |  AI(1P) {min(o['p1_hp'], HP_MAX):3d} : {min(o['p2_hp'], HP_MAX):3d} CPU(2P)"
                           f"  |  计时 {o['timer']}s  |  比分 {st_d['kills'][0]}-{st_d['kills'][1]}")
            else:
                root.title(f"AI-Fighter · 拳皇97 实时  |  回合结束  比分 {st_d['kills'][0]}-{st_d['kills'][1]}")

    # ---------------------------------------------------------------- 3. 主循环：自己控节拍，精确到毫秒
    st_d["next"] = time.perf_counter()
    work = 0.0
    while not closed["v"]:
        tw = time.perf_counter()
        o = env.obs()
        rs = env.round_state(o)
        if rs == "fighting":
            if not st_d["in_fight"]:
                bot.reset(o)
                st_d["in_fight"] = True
            d, b = bot.next_input(o)
            env.step(d, b, 1)
        else:
            if st_d["in_fight"]:
                st_d["in_fight"] = False
                if o["p2_hp"] <= 0 or o["p2_hp"] > HP_MAX:
                    who, st_d["kills"][0] = "AI(1P) 胜", st_d["kills"][0] + 1
                elif o["p1_hp"] <= 0 or o["p1_hp"] > HP_MAX:
                    who, st_d["kills"][1] = "CPU(2P) 胜", st_d["kills"][1] + 1
                else:
                    who = "时间到"
                print(f"[watch] KO: {who}  P1={o['p1_hp']} P2={o['p2_hp']}  "
                      f"比分 {st_d['kills'][0]}-{st_d['kills'][1]}  (帧 {st_d['n']})", flush=True)
            env.step(5, "", 1)   # 回合间隙：放任 WINNER 动画/下一回合开场
        render(o, rs)
        st_d["n"] += 1
        work += time.perf_counter() - tw
        if args.frames and st_d["n"] >= args.frames:
            el = time.perf_counter() - st_d["t_start"]
            print(f"[watch] 自测结束：{st_d['n']} 帧 / {el:.2f}s = {st_d['n'] / el:.1f} fps（显示 {st_d['shown']} 帧，"
                  f"目标 {fps * args.speed:.2f} fps，平均每帧处理 {work / st_d['n'] * 1000:.1f}ms）", flush=True)
            on_close()
            break
        # 等待下一帧：期间处理窗口事件；最后 1ms 自旋
        st_d["next"] += period
        while not closed["v"]:
            try:
                root.update()
            except tk.TclError:
                closed["v"] = True
                break
            remaining = st_d["next"] - time.perf_counter()
            if remaining <= 0:
                break
            if remaining > 0.002:
                time.sleep(remaining - 0.0012)
        lag = time.perf_counter() - st_d["next"]
        if lag > 0.25:      # 窗口被拖动/系统卡顿：重新对齐，不追帧
            st_d["next"] = time.perf_counter()


if __name__ == "__main__":
    main()