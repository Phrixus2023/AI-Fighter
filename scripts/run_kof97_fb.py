"""KOF97 @ FBNeo 无头白盒：帧级 AI 打整场（可复现），可录 GIF 集锦。

用法（PowerShell，项目根目录）::

    .venv\\Scripts\\python.exe scripts\\run_kof97_fb.py --bot            # 帧级规则 AI 打一场
    .venv\\Scripts\\python.exe scripts\\run_kof97_fb.py --bot --gif      # 同时抽帧，结束时合成 highlights.gif
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_fighter.kof97_fb import HP_MAX, KOF97FBEnv, KOF97FBBot, OUT_DIR  # noqa: E402


def winner_of(o: dict) -> str:
    """KO 下溢（>103 或 0）或计时到 0 时按血量判赢家。"""
    p1k = o["p1_hp"] <= 0 or o["p1_hp"] > HP_MAX
    p2k = o["p2_hp"] <= 0 or o["p2_hp"] > HP_MAX
    if p1k and not p2k:
        return "P2"
    if p2k and not p1k:
        return "P1"
    return "P1" if o["p1_hp"] >= o["p2_hp"] else "P2"


def wait_next_round(env: KOF97FBEnv, max_frames: int = 3600, on_frame=None) -> bool:
    """KO 之后等下一回合真正开打（血量回到 1..103 且计时重置回 60s）。"""
    for _ in range(max_frames):
        env.env.wait(1)
        o = env.obs()
        if on_frame is not None:
            on_frame(o)
        if env.round_state(o) == "fighting" and o["timer"] is not None and o["timer"] >= 59:
            return True
    return False


def build_gif(clips: list[list], path: Path, scale: int = 2, step: int = 2, ms: int = 33) -> None:
    """把每回合的抽帧（RGB ndarray 列表）拼成一个 GIF 集锦。"""
    from PIL import Image

    frames = []
    for clip in clips:
        for arr in clip[::step]:
            im = Image.fromarray(arr, "RGB")
            if scale != 1:
                im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
            frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=128))
    if not frames:
        return
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=ms, loop=0, optimize=True)
    print(f"GIF -> {path} ({len(frames)} 帧, {path.stat().st_size/1e6:.1f} MB)")


def main() -> int:
    ap = argparse.ArgumentParser(description="KOF97 FBNeo 无头白盒：AI 打整场 3v3")
    ap.add_argument("--bot", action="store_true", help="帧级规则 AI 打（默认）")
    ap.add_argument("--max-rounds", type=int, default=6)
    ap.add_argument("--gif", action="store_true", help="抽帧录 GIF 集锦")
    ap.add_argument("--tag", default="match")
    args = ap.parse_args()

    t0 = time.time()
    env = KOF97FBEnv()
    st = env.boot_to_match(shot=True)
    print(f"boot: {st}  frames={env.frame_no}  {time.time()-t0:.1f}s")
    if st != "fighting":
        return 1

    rounds: list[dict] = []
    bot = KOF97FBBot(env)
    clips: list[list] = []
    rolling: deque = deque(maxlen=45)

    def grab(_o, _f=None) -> None:
        rolling.append(env.env.frame.to_rgb())

    while len(rounds) < args.max_rounds:
        rolling.clear()
        res = bot.play(max_frames=5000, on_frame=grab if args.gif else None)
        o = res["obs"]
        if res["state"] == "timeout":
            print(f"回合 {len(rounds)+1}: 打满 5000 帧仍未分胜负 {KOF97FBEnv.format_obs(o)}")
            break
        win = winner_of(o)
        rounds.append({"round": len(rounds) + 1, "frames": res["frames"], "why": res["state"],
                       "winner": win, "p1_hp": o["p1_hp"], "p2_hp": o["p2_hp"],
                       "timer": o["timer"]})
        print(f"回合 {len(rounds)}: {res['state']}  {win} 胜  P1={o['p1_hp']} P2={o['p2_hp']}"
              f"  用时 {res['frames']} 帧 / 计时剩 {o['timer']}s")
        clip = list(rolling) if args.gif else []
        env.env.wait(20)
        env.env.frame.save_png(OUT_DIR / f"{args.tag}_ko{len(rounds)}_{win}.png")
        if args.gif:  # KO 之后再来 20 帧（WINNER 动画）
            for _ in range(20):
                env.env.wait(1)
                clip.append(env.env.frame.to_rgb())
            clips.append(clip)
        if not wait_next_round(env):
            print("等不到下一回合（计时没重置）→ 整场结束")
            break
        print(f"  → 下一回合开打: {KOF97FBEnv.format_obs(env.obs())}")

    p1_w = sum(1 for r in rounds if r["winner"] == "P1")
    p2_w = sum(1 for r in rounds if r["winner"] == "P2")
    print(f"=== 结果: P1 {p1_w} - {p2_w} P2   （{len(rounds)} 回合，"
          f"{env.frame_no} 帧，{time.time()-t0:.1f}s） ===")
    env.env.frame.save_png(OUT_DIR / f"{args.tag}_end.png")
    if args.gif and clips:
        build_gif(clips, OUT_DIR / "highlights.gif")
    env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())