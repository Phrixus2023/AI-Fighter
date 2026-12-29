"""KOF97 @ NeoGeoLauncher 命令行入口。

用法（PowerShell，项目根目录）：
    .venv\\Scripts\\python.exe scripts\\run_kof97.py boot
    .venv\\Scripts\\python.exe scripts\\run_kof97.py fight --seconds 12
    .venv\\Scripts\\python.exe scripts\\run_kof97.py hp
    .venv\\Scripts\\python.exe scripts\\run_kof97.py state        # F5 存档→RAM 读血量/坐标/计时
    .venv\\Scripts\\python.exe scripts\\run_kof97.py state --compare   # 顺带和截图血条对照
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def cmd_boot(args) -> int:
    from ai_fighter.kof97 import KOF97Env

    if args.restart:  # 窗口可能已经关了：先重启再绑窗口
        KOF97Env.restart()
        time.sleep(args.first_wait)
    env = KOF97Env()
    env.boot_to_match(fresh=args.restart, wait_first=args.first_wait, shot=True)
    p1, p2 = env.hp_pct()
    print(f"HP after boot: P1={p1*100:.0f}%  P2={p2*100:.0f}%")
    print("screenshots ->", env.out_dir)
    return 0


def cmd_fight(args) -> int:
    from ai_fighter.kof97 import KOF97Env

    if args.boot:  # 窗口可能已经关了：先重启再绑窗口
        KOF97Env.restart()
        time.sleep(7.0)
    env = KOF97Env()
    if args.boot:
        env.boot_to_match(fresh=False)
    p1, p2 = env.hp_pct()
    print(f"start HP: P1={p1*100:.0f}%  P2={p2*100:.0f}%")
    env.shot("10_before_fight.png")
    if args.ram:
        res = env.ram_ai(seconds=args.seconds)
        time.sleep(0.5)
        env.shot("21_ram_ai_end.png")
        print(f"结束观测: {env.observe_str()}")
        print(f"回合记录: {res['rounds']}")
        return 0
    log = env.rush_ai(seconds=args.seconds)
    env.shot("11_after_fight.png")
    p1b, p2b = env.hp_pct()
    print(f"end HP:   P1={p1b*100:.0f}%  P2={p2b*100:.0f}%")
    alive_p2 = [e["p2"] for e in log if e["p2"] > 0] or [p2b]
    dealt = max(0.0, p2 - min(alive_p2))
    taken = max(0.0, p1 - p1b)
    print(f"this run: P2 lost {dealt*100:.0f}% HP, P1 lost {taken*100:.0f}% HP")
    print("screenshots ->", env.out_dir)
    return 0


def cmd_hp(args) -> int:
    from ai_fighter.kof97 import KOF97Env

    env = KOF97Env()
    img = env.env.screenshot()
    p1px, p2px = env.hp_pixels(img)
    p1, p2 = env.hp_pct(img)
    print(f"pixels P1={p1px}  P2={p2px}  ->  P1={p1*100:.0f}%  P2={p2*100:.0f}%")
    return 0


def cmd_state(args) -> int:
    """F5 存档 → 解 NGLSTATE → 直接读 68K 工作 RAM 里的血量/坐标/镜头/计时。"""
    from ai_fighter.kof97 import KOF97Env
    from ai_fighter.nglstate import format_obs

    env = KOF97Env()
    st = env.save_state()
    obs = st.kof97()
    print(f"RAM 快照: {st.header['uncompressed_size']} 字节（解压后），68K 工作 RAM 64KB 已定位")
    print("RAM 观测: " + format_obs(obs))
    if args.compare:
        img = env.env.screenshot()
        p1px, p2px = env.hp_pixels(img)
        p1, p2 = env.hp_pct(img)
        print(f"截图血条: P1={p1px}px({p1*100:.0f}%)  P2={p2px}px({p2*100:.0f}%)"
              f"  | RAM 换算像素: P1={obs['p1_hp_pct']*208:.0f}px  P2={obs['p2_hp_pct']*208:.0f}px")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="KOF97 via NeoGeoLauncher")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("boot", help="(重启并)自动走菜单进入对战")
    b.add_argument("--no-fresh", dest="restart", action="store_false", help="不重启，直接在当前窗口走菜单")
    b.add_argument("--first-wait", type=float, default=6.5)
    b.set_defaults(func=cmd_boot)

    f = sub.add_parser("fight", help="进入对战后跑简易 AI")
    f.add_argument("--seconds", type=float, default=12.0)
    f.add_argument("--no-boot", dest="boot", action="store_false", help="不重新启动，直接在当前对局里打")
    f.add_argument("--ram", action="store_true", help="用 RAM 白盒观测定距出招的距控 AI（ram_ai）")
    f.set_defaults(func=cmd_fight, boot=True)

    h = sub.add_parser("hp", help="读取当前血条百分比")
    h.set_defaults(func=cmd_hp)

    s = sub.add_parser("state", help="F5 存档→解 NGLSTATE→从 68K RAM 读血量/坐标/计时")
    s.add_argument("--compare", action="store_true", help="同时截血条图做对照")
    s.set_defaults(func=cmd_state)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())