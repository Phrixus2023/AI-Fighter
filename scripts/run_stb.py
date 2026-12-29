#!/usr/bin/env python
"""Super Tilt Bro 无头运行 / AI 操控入口脚本。

示例::

    # 跑一遍默认演示：P1 右走 44 帧后连按 4 次 A 攻击站立不动的 P2，打印伤害
    .venv\\Scripts\\python.exe scripts/run_stb.py --demo

    # 自定义脚本（帧数:动作名，逗号分隔），并把关键画面存到 out/stb_run
    .venv\\Scripts\\python.exe scripts/run_stb.py --script "44:RIGHT,5:ATTACK,25:NOOP,5:ATTACK"

    # 让规则 AI 自己打 N 帧（读 RAM 坐标/伤害 → 自己决定走位和出招）
    .venv\\Scripts\\python.exe scripts\\run_stb.py --ai 900

    # 随机动作探索 N 步，看伤害与画面
    .venv\\Scripts\\python.exe scripts/run_stb.py --random 400 --seed 7

    # 只验证环境：开机→对战、即时存档重置确定性、速度
    .venv\\Scripts\\python.exe scripts/run_stb.py --selftest

    # 换 Nestopia 内核
    .venv\\Scripts\\python.exe scripts/run_stb.py --core nestopia --demo
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_fighter.stb import (  # noqa: E402
    ACTION_ID, FCEUMM, OPENING_P1_SCRIPT, STB_ACTIONS, STB_ROM, STBEnv,
)


def shots_dir(p: str) -> Path:
    d = Path(p)
    d.mkdir(parents=True, exist_ok=True)
    return d


def print_status(env: STBEnv, tag: str) -> None:
    d = env.damage()
    print(f"[{tag}] 帧={env.frames_in_match:4d}  P1伤害={d['p1']:3d}%  P2伤害={d['p2']:3d}%  "
          f"(镜像 {d['p1_mirror']}/{d['p2_mirror']})")


def cmd_demo(env: STBEnv, args) -> int:
    out = shots_dir(args.out)
    f = env.boot()
    f.save_png(out / "01_match_start.png")
    print_status(env, "开局")
    env.run_script(OPENING_P1_SCRIPT)
    env.screenshot(out / "02_p1_walk_attack.png")
    print_status(env, "P1 右走44+攻击")
    for i in range(int(args.attacks) - 1):
        env.run_script("5:ATTACK,25:NOOP")
    env.screenshot(out / "03_p1_after_attacks.png")
    print_status(env, "连打结束")
    print(f"画面已保存到 {out}")
    return 0


def cmd_script(env: STBEnv, args) -> int:
    out = shots_dir(args.out)
    env.boot()
    env.screenshot(out / "00_match_start.png")
    print_status(env, "开局")
    env.run_script(args.script, args.p2_script)
    env.screenshot(out / "01_after_script.png")
    print_status(env, "脚本执行完")
    print(f"画面已保存到 {out / '01_after_script.png'}")
    return 0


def cmd_random(env: STBEnv, args) -> int:
    out = shots_dir(args.out)
    rng = random.Random(args.seed)
    names = [n for n, _ in STB_ACTIONS if n not in ("PAUSE",)]
    env.boot()
    env.reset()
    env.screenshot(out / "00_start.png")
    print_status(env, "开局")
    t0 = time.perf_counter()
    for i in range(args.random):
        a = rng.choice(names)
        frames = rng.choice((3, 5, 8, 12, 20))
        env.step(a, "NOOP", frames)
    dt = time.perf_counter() - t0
    env.screenshot(out / "01_after_random.png")
    print_status(env, f"随机 {args.random} 段动作后")
    print(f"模拟 {env.frames_in_match} 帧用时 {dt:.2f}s = {env.frames_in_match / dt:.0f} fps（含 take 画面）")
    return 0


def cmd_ai(env: STBEnv, args) -> int:
    from ai_fighter.stb import STBBot

    out = shots_dir(args.out)
    env.boot()
    env.screenshot(out / "ai_00_start.png")
    print_status(env, "开局（AI 接管）")
    bot = STBBot(env)
    log = bot.play(args.ai, report_every=60)
    env.screenshot(out / "ai_01_end.png")
    d = env.damage()
    ko = bool(log and log[-1].get("ko"))
    if ko:
        print(f"AI 在第 {log[-1]['frame']} 帧（{log[-1]['frame'] / 60:.1f} 秒）把对手打出界，KO 一次！")
    else:
        print_status(env, "AI 打完后")
        print(f"AI 打了 {args.ai} 帧，P2 伤害 {d['p2']}%、P1 伤害 {d['p1']}%")
    print(f"画面已保存到 {out}")
    return 0


def cmd_selftest(env: STBEnv, args) -> int:
    out = shots_dir(args.out)
    env.boot()
    env.screenshot(out / "selftest_match_start.png")
    ram0 = env.read_ram()
    d0 = env.damage()
    print(f"开机→对战 帧数={env.core.frames_run} fps={env.core.av_info.timing.fps:.2f} "
          f"画面={env.last_frame.width}x{env.last_frame.height} 伤害={d0}")

    # 1) 即时存档重置：连续两次 reset 后 RAM 逐字节一致
    env.reset(); a = env.read_ram()
    env.reset(); b = env.read_ram()
    assert a == b, "reset 后 RAM 不一致"
    print("即时存档重置确定性: PASS（RAM 2048B 逐字节一致）")

    # 2) 同一段输入重放：RAM 与画面逐字节一致（连按两次 A 确保命中：第一次挥空，第二次命中）
    hit_script = OPENING_P1_SCRIPT + ",5:ATTACK,25:NOOP"
    env.reset(); env.run_script(hit_script); ram_a = env.read_ram(); shot_a = bytes(env.last_frame.raw)
    env.reset(); env.run_script(hit_script); ram_b = env.read_ram(); shot_b = bytes(env.last_frame.raw)
    assert ram_a == ram_b and shot_a == shot_b, "重放不一致"
    print("同输入重放一致性: PASS（RAM + 画面逐字节一致）")

    # 3) 动作生效与白盒伤害：P1 命中后 P2 伤害 > 0，P1 不变
    p1_hit, p2_hit = env.damage()["p1"], env.damage()["p2"]
    assert p1_hit == 0 and p2_hit > 0, f"期望 P2 受伤，实际 P1={p1_hit} P2={p2_hit}"
    env.screenshot(out / "selftest_after_attack.png")
    print(f"动作注入 + RAM 伤害字段: PASS（P1={p1_hit}% P2={p2_hit}%，地址 0x2C/0x2D 与 HUD 一致）")

    # 4) 速度
    t0 = time.perf_counter()
    env.reset()
    for i in range(300):
        env.step("RIGHT" if i % 50 < 35 else "ATTACK", "NOOP", 1)
    dt = time.perf_counter() - t0
    print(f"吞吐: 300 帧 {dt:.3f}s = {300 / dt:.0f} fps（单帧 step 含 RAM 读取）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Super Tilt Bro 无头运行 / AI 操控")
    ap.add_argument("--core", choices=["fceumm", "nestopia"], default="fceumm")
    ap.add_argument("--demo", action="store_true", help="默认演示：贴近 + 连打，观察伤害")
    ap.add_argument("--attacks", type=int, default=4, help="--demo 连打次数")
    ap.add_argument("--script", type=str, default=None, help='P1 脚本，如 "44:RIGHT,5:ATTACK,25:NOOP"')
    ap.add_argument("--p2-script", type=str, default=None, help="P2 脚本（可选）")
    ap.add_argument("--ai", type=int, default=None, metavar="FRAMES", help="规则 AI 自己打 FRAMES 帧")
    ap.add_argument("--random", type=int, default=None, metavar="N", help="随机动作段数")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=str, default=str(ROOT / "out" / "stb_run"))
    args = ap.parse_args()
    if not (args.demo or args.script or args.random or args.selftest or args.ai):
        args.demo = True

    core_path = FCEUMM if args.core == "fceumm" else ROOT / "vendor" / "nes" / "nestopia_libretro.dll"
    with STBEnv(rom_path=STB_ROM, core_path=core_path) as env:
        if args.ai:
            return cmd_ai(env, args)
        if args.selftest:
            return cmd_selftest(env, args)
        if args.script:
            return cmd_script(env, args)
        if args.random:
            return cmd_random(env, args)
        return cmd_demo(env, args)


if __name__ == "__main__":
    raise SystemExit(main())