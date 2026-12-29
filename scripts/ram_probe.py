"""RAM 探针：定位拳皇的血量、位置、计时、能量槽等内存变量。

两种用法：

1) 定点观察（推荐先做这个）——盯住候选地址，看它随对局怎么变：
       ram_probe.py kof98 --state-in out\\fight.state --watch 0x108239,0x108439 --watch-frames 600
   只打印数值发生变化的帧，能一眼看出哪个地址是血量（被打就掉）。

2) 全量差分——跑若干帧，把前后 64KB RAM 的差异列出来并按连续区间归并：
       ram_probe.py kof98 --state-in out\\fight.state --frames 120 --seq "0x..." --out out\\diff.txt
   适合从零找“对局中会变”的变量；如果先乱按/被打一顿再比对，血量、计时、坐标都会露出来。

地址一律写 68K 地址（0x100000 起），脚本内部换算成 FBNeo 68K RAM 的偏移（addr - 0x100000）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_fighter.memmap import candidates  # noqa: E402
from ai_fighter.neogeo import NeoGeoEnv  # noqa: E402


def parse_addrs(text: str) -> list[int]:
    out = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if part:
            out.append(int(part, 16) if part.lower().startswith("0x") else int(part))
    return out


def watch(env: NeoGeoEnv, addrs: list[int], frames: int, seq: str, sample_every: int) -> None:
    print(f"观察 {frames} 帧" + (f"，期间执行脚本 {seq!r}" if seq else "，期间保持中立"))
    print("帧号  " + "  ".join(f"{a:#08x}" for a in addrs))
    last = [env.peek8(a) for a in addrs]
    print(f"{0:>5}  " + "  ".join(f"{v:^10}" for v in last) + "   (起始)")

    segments = [(frames, 0, 0)] if not seq else []
    if seq:
        from ai_fighter.neogeo import parse_script
        segments = parse_script(seq)

    f = 0
    for seg_frames, mask, _ in segments:
        for _ in range(seg_frames):
            env.step(mask)
            f += 1
            if f % sample_every:
                continue
            cur = [env.peek8(a) for a in addrs]
            if cur != last:
                print(f"{f:>5}  " + "  ".join(f"{v:#04x}({v:>3})" for v in cur))
                last = cur
    print(f"结束于第 {f} 帧，最终值: " + "  ".join(f"{a:#08x}={v:#04x}" for a, v in zip(addrs, last)))


def diff_ram(env: NeoGeoEnv, frames: int, seq: str, out_path: Path, max_print: int) -> None:
    before = env.ram()
    if seq:
        env.play_script(seq)
    else:
        env.wait(frames)
    after = env.ram()
    if before.size != after.size:
        print("警告：前后 RAM 大小不同，无法差分")
        return
    changed = np.flatnonzero(before != after)
    print(f"比对 {frames if not seq else env.core.frames_run} 帧：RAM {after.size} 字节中变化了 {changed.size} 字节")

    # 归并成连续区间
    runs: list[tuple[int, int]] = []
    if changed.size:
        start = prev = int(changed[0])
        for v in changed[1:]:
            v = int(v)
            if v == prev + 1:
                prev = v
            else:
                runs.append((start, prev))
                start = prev = v
        runs.append((start, prev))

    print(f"变化区间数: {len(runs)}")
    lines = []
    for s, e in runs:
        lo, hi = 0x100000 + s, 0x100000 + e
        b = " ".join(f"{x:02x}" for x in before[s:e + 1][:24])
        a = " ".join(f"{x:02x}" for x in after[s:e + 1][:24])
        more = " ..." if e - s + 1 > 24 else ""
        lines.append(f"{lo:#08x}-{hi:#08x} len={e - s + 1:<3} before[{b}{more}] -> after[{a}{more}]")
    for line in lines[:max_print]:
        print(" ", line)
    if len(lines) > max_print:
        print(f"  …… 其余 {len(lines) - max_print} 个区间见文件")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"完整差异已写入: {out_path}")

    # 顺带把候选地址当前值打出来
    game = env.rom_path.stem.lower()
    cands = candidates(game)
    if cands:
        print("候选地址当前值：")
        for name, m in cands.items():
            print(f"  {name:<8} {m.addr:#08x}  变化前={before[m.offset]:#04x}  变化后={after[m.offset]:#04x}  ({m.note})")


def main() -> int:
    ap = argparse.ArgumentParser(description="拳皇 RAM 探针")
    ap.add_argument("game", nargs="?", default="kof98")
    ap.add_argument("--rom", help="直接指定 ROM zip 路径")
    ap.add_argument("--state-in", help="读取即时存档（推荐：先停在能操作的局面再探）")
    ap.add_argument("--boot-frames", type=int, default=300, help="没有 --state-in 时先空跑多少帧")
    ap.add_argument("--frames", type=int, default=60, help="两次快照之间跑的帧数（或 --watch 的默认观察帧数）")
    ap.add_argument("--seq", default="", help="期间执行的操作脚本，如 \"8x2A,120x5\"")
    ap.add_argument("--watch", default="", help="要盯的 68K 地址列表，如 0x108239,0x108439")
    ap.add_argument("--watch-frames", type=int, default=0, help="--watch 模式下观察的帧数（默认沿用 --frames）")
    ap.add_argument("--sample-every", type=int, default=1, help="--watch 模式每 N 帧采样一次")
    ap.add_argument("--out", help="全量差分的输出文件（默认 out/ram_diff_<game>.txt）")
    ap.add_argument("--max-print", type=int, default=40, help="终端最多打印多少个变化区间")
    args = ap.parse_args()

    try:
        if args.rom:
            env = NeoGeoEnv(Path(args.rom), system_dir=ROOT / "roms", save_dir=ROOT / "saves")
        else:
            env = NeoGeoEnv.for_game(args.game)
    except Exception as exc:
        print(f"启动失败: {exc}")
        return 2

    with env:
        print(f"已加载 {env.rom_path.name}，68K RAM {env.ram_size} 字节")
        if args.state_in:
            env.load_state_file(args.state_in)
            print(f"已读档: {args.state_in}")
        elif args.boot_frames > 0:
            env.wait(args.boot_frames)
            print(f"已空跑 {args.boot_frames} 帧")

        if args.watch:
            frames = args.watch_frames or args.frames
            watch(env, parse_addrs(args.watch), frames, args.seq, args.sample_every)
        else:
            out = Path(args.out) if args.out else ROOT / "out" / f"ram_diff_{args.game}.txt"
            diff_ram(env, args.frames, args.seq, out, args.max_print)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())