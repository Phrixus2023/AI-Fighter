"""在 FBNeo 内核里加载拳皇 ROM，跑若干帧并截图，同时报告运行速度 / RAM / 核心选项。

示例：
    .venv\\Scripts\\python.exe scripts\\run_rom.py kof98 --frames 600 --shot out\\kof98_600.png
    .venv\\Scripts\\python.exe scripts\\run_rom.py kof98 --seq "200x5c,30x5s,60x5" --shot out\\seq.png
    .venv\\Scripts\\python.exe scripts\\run_rom.py kof98 --seq "8x2A" --state-in out\\fight.state --shot out\\punch.png
    .venv\\Scripts\\python.exe scripts\\run_rom.py kof98 --frames 0 --seq "..." --state-out out\\fight.state

脚本 DSL：逗号分隔的片段，每段 "<帧数>x<方向1-9><可选按键 A/B/C/D/s=START/c=COIN>"，例如：
    "240x5c"      —— 投币并等 240 帧
    "10x5s"       —— 按 START 10 帧
    "20x2A"       —— 蹲下轻拳按住 20 帧
    "6x6"         —— 向右走 6 帧
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_fighter.libretro_core import MEMORY_SYSTEM_RAM  # noqa: E402
from ai_fighter.neogeo import KNOWN_GAMES, NeoGeoEnv  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="用 FBNeo 内核运行拳皇 ROM 并截图")
    ap.add_argument("game", nargs="?", default="kof98", help="游戏短名（kof98/kof97）或 FBNeo romset 名")
    ap.add_argument("--rom", help="直接指定 ROM zip 路径（优先于 game）")
    ap.add_argument("--frames", type=int, default=300, help="无 --seq 时保持中立跑的帧数")
    ap.add_argument("--seq", default="", help="操作脚本，见文件头说明")
    ap.add_argument("--shot", help="截图保存路径（默认 out/<game>_<帧数>.png）")
    ap.add_argument("--state-in", help="先读取即时存档")
    ap.add_argument("--state-out", help="跑完后保存即时存档")
    ap.add_argument("--option", action="append", default=[], metavar="KEY=VALUE", help="传给内核的核心选项")
    ap.add_argument("--verbose", action="store_true", help="打印内核日志/消息")
    args = ap.parse_args()

    options = {}
    for kv in args.option:
        k, _, v = kv.partition("=")
        options[k] = v

    try:
        if args.rom:
            env = NeoGeoEnv(Path(args.rom), system_dir=ROOT / "roms", save_dir=ROOT / "saves",
                            options=options, headless_log=args.verbose)
        else:
            env = NeoGeoEnv.for_game(args.game, options=options, headless_log=args.verbose)
    except Exception as exc:
        print(f"启动失败: {exc}")
        return 2

    with env:
        info = env.core.system_info()
        print(f"内核: {info.library_name.decode()} {info.library_version.decode()}")
        av = env.core.av_info
        print(f"画面: {av.geometry.base_width}x{av.geometry.base_height} @ {av.timing.fps:.3f} fps"
              f"（真实街机约 59.6 fps）")
        print(f"SYSTEM_RAM(68K RAM): {env.ram_size} 字节 ({env.ram_size / 1024:.0f} KB)")
        if env.core.memory_blocks:
            print("内存区段:", [(b.name, hex(b.start), hex(b.length)) for b in env.core.memory_blocks])
        print(f"核心选项条数: {len(env.core.core_defaults)}")

        if args.state_in:
            env.load_state_file(args.state_in)
            print(f"已读取即时存档: {args.state_in}")

        t0 = time.perf_counter()
        if args.seq:
            env.play_script(args.seq)
        elif args.frames > 0:
            env.wait(args.frames)
        dt = time.perf_counter() - t0
        n = env.core.frames_run
        if dt > 0 and n:
            print(f"共跑 {n} 帧，用时 {dt:.2f}s，速度 {n / dt:.0f} fps（实机速度的 {n / dt / 59.6:.1f} 倍）")

        shot = Path(args.shot) if args.shot else ROOT / "out" / f"{args.game}_{env.core.frames_run}.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        if env.frame is None:
            print("没有画面帧，无法截图")
        else:
            env.frame.save_png(shot)
            print(f"截图已保存: {shot}")

        if args.state_out:
            env.save_state_file(args.state_out)
            print(f"即时存档已保存: {args.state_out} ({Path(args.state_out).stat().st_size} 字节)")

        if args.verbose:
            print("内核消息:", env.core._messages[-10:])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())