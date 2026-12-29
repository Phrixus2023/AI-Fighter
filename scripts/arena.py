"""AI-Fighter 擂台 CLI：AI 报名（自动识别模型）→ 两两对打 → Elo 排行榜。

用法（项目根目录下）:
    # 1) 报名内置规则 AI（三档打法，可以直接开赛）
    .venv\\Scripts\\python.exe scripts\\arena.py init-builtins

    # 2) 报名一个 OpenAI 兼容接口的 AI（本地 llama-server / Yao / 云端 API 都行）
    #    握手会自动识别它实际在服务的模型（GET /models，失败则 chat 响应里的 model 字段）
    .venv\\Scripts\\python.exe scripts\\arena.py join --id qwen-local --name "Qwen 本地" \\
        --kind http --base-url http://127.0.0.1:7180/v1 --api-key <你的token> --model qwen3.5-9b

    # 3) 看谁报名了、模型识别结果
    .venv\\Scripts\\python.exe scripts\\arena.py list

    # 4) 开打：全员循环赛 / 指定两个 / 指定参赛者
    .venv\\Scripts\\python.exe scripts\\arena.py run                     # 全员两两打一场（先胜2回合）
    .venv\\Scripts\\python.exe scripts\\arena.py run --a rule-v1 --b qwen-local
    .venv\\Scripts\\python.exe scripts\\arena.py run --ids rule-v1 rule-rush --first-to 1
    .venv\\Scripts\\python.exe scripts\\arena.py run --decide-every 20   # HTTP 文本模型每 20 帧决策一次

    # 5) 看排行榜（同时一直写在 out\\arena\\leaderboard.md / .json）
    .venv\\Scripts\\python.exe scripts\\arena.py show
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_fighter.arena import (  # noqa: E402
    ARENA_DIR, STATUS_LABEL, Leaderboard, builtin_model_id, canonical_builtin_record,
    canonical_http_record, choose_http_plan, identify_http, make_player, model_status,
    pick_http_model, play_match,
)
from ai_fighter.kof97_fb import KOF97FBEnv, plan_from, plan_order_names  # noqa: E402

REGISTRY_PATH = ARENA_DIR / "contestants.json"

# 身份规则：不手填 ID / 名称；内置规则 AI 唯一身份 KOF97FBBot（自适应，不再分档位），
# HTTP AI 的身份是接口识别出的模型型号
BUILTINS = [
    ("adaptive", "内置规则 AI · 自适应打法：自己选队，按战局切换稳健/压制/游斗（非大模型）"),
]


def _load_registry() -> dict:
    from ai_fighter.arena import _load_json, _save_json
    data = _load_json(REGISTRY_PATH, None)
    if not isinstance(data, dict) or "contestants" not in data:
        data = {"version": 1, "contestants": {}}
    return data


def _save_registry(data: dict) -> None:
    from ai_fighter.arena import _save_json
    _save_json(REGISTRY_PATH, data)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- join / init
def cmd_init_builtins(args) -> None:
    reg = _load_registry()
    lb = Leaderboard()
    for profile, desc in BUILTINS:
        rec = canonical_builtin_record(profile, note=desc)
        cid = rec["id"]
        rec["joined_at"] = _now()
        reg["contestants"][cid] = rec
        lb.ensure_player(rec)
        print(f"[join] 内置选手已登记: {cid}  模型: {rec['model_detected']}")
    _save_registry(reg)
    lb.save()


def cmd_join(args) -> None:
    """报名：身份只用识别出来的模型名称/型号（不接受手填 ID、名称）。"""
    reg = _load_registry()
    if args.kind == "builtin":
        desc = BUILTINS[0][1]
        rec = canonical_builtin_record("adaptive", note=desc)
        mid = rec["id"]
        if mid in reg["contestants"] and not args.replace:
            print(f"[join] {mid} 已存在；要覆盖请加 --replace")
            return
        rec["joined_at"] = _now()
    else:
        if not args.base_url:
            print("[join] --kind http 需要 --base-url（如 http://127.0.0.1:7180/v1）")
            return
        info = identify_http(args.base_url, args.api_key, None)
        try:
            rec = canonical_http_record(args.base_url, args.api_key, info, args.model)
        except ValueError as e:
            print(f"[join] {e}")
            if info.get("available_models"):
                print("       接口返回的模型列表: " + ", ".join(info["available_models"][:12]))
            elif info.get("detect_error"):
                print(f"       识别错误: {info['detect_error']}")
            return
        mid = rec["id"]
        if mid in reg["contestants"] and not args.replace:
            print(f"[join] {mid} 已存在；要覆盖请加 --replace")
            return
        rec["joined_at"] = _now()
        print(f"[join] 握手识别模型: {mid}  [{rec['detect_method']}]")
        if info.get("available_models"):
            print(f"       接口可用模型: {', '.join(info['available_models'][:8])}")
        print("       ✅ 身份 = 接口识别出的模型型号（不接受手填 ID/名称）")
    reg["contestants"][rec["id"]] = rec
    _save_registry(reg)
    lb = Leaderboard()
    lb.ensure_player(rec)
    lb.save()
    print(f"[join] 已加入擂台: {rec['id']}  模型: {rec['model_detected']}  状态: {STATUS_LABEL[model_status(rec)]}")


def cmd_leave(args) -> None:
    reg = _load_registry()
    if args.id not in reg["contestants"]:
        print(f"[leave] 没有 {args.id}")
        return
    del reg["contestants"][args.id]
    _save_registry(reg)
    print(f"[leave] 已移除报名 {args.id}（历史战绩保留在排行榜里）")


def cmd_list(args) -> None:
    reg = _load_registry()
    cs = reg["contestants"]
    if not cs:
        print("（还没有 AI 报名；先跑 scripts/arena.py init-builtins 或 join）")
        return
    print(f"{'模型型号（身份）':<40} {'类型':<10} {'来源/接口':<44} {'状态'}")
    print("-" * 122)
    for c in cs.values():
        src = c.get("base_url") or (f"内置规则 · {c.get('profile')}" if c.get("kind") == "builtin" else "—")
        print(f"{c['id']:<40} {c.get('kind', ''):<10} {str(src):<44} "
              f"{STATUS_LABEL[model_status(c)]}")


# --------------------------------------------------------------------------- run
def _pairs_from_args(args, cs: dict) -> list[tuple[str, str]]:
    if args.a and args.b:
        return [(args.a, args.b)]
    ids = args.ids or list(cs.keys())
    for i in ids:
        if i not in cs:
            raise SystemExit(f"没有报名选手 {i}")
    pairs = []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            pairs.append((ids[i], ids[j]))
            if args.double:
                pairs.append((ids[j], ids[i]))
    return pairs


def _contestant_plan(rec: dict, taken=None) -> dict:
    """给参赛 AI 定选人/排序方案：内置自适应 AI 自己随机选队；HTTP AI 赛前直接问模型自选 3 人与顺序；
    与对手撞人时自动顺延/回退到不重叠角色（KOF97 不允许重复选人）。"""
    if rec.get("kind") == "builtin":
        return plan_from("adaptive", taken=taken)
    model = rec.get("chat_model") or rec.get("declared_model") or rec.get("model_detected")
    return choose_http_plan(rec["base_url"], rec.get("api_key"), model, taken=taken)


def cmd_run(args) -> None:
    reg = _load_registry()
    cs = reg["contestants"]
    if not cs:
        print("还没有 AI 报名：先 scripts/arena.py init-builtins")
        return
    pairs = _pairs_from_args(args, cs)
    if not pairs:
        print("没有可打的对阵")
        return
    lb = Leaderboard()
    print(f"[arena] 赛制：先胜 {args.first_to} 回合 · 共 {len(pairs)} 场 · 单回合上限 {args.max_frames} 帧")
    t_all = time.perf_counter()
    for idx, (aid, bid) in enumerate(pairs, 1):
        ca, cb = cs[aid], cs[bid]
        print(f"\n=== [{idx}/{len(pairs)}] {ca['name']}(1P) vs {cb['name']}(2P) ===", flush=True)
        t0 = time.perf_counter()
        env = KOF97FBEnv()
        try:
            # 真实双人投币入局：两边各自投币 + START，AI 主动选 3 人 + 主动排序（不再让 2P 当 CPU）
            p1_plan = _contestant_plan(ca)
            p2_plan = _contestant_plan(cb, taken=p1_plan["picks"])
            src = p1_plan.get("source") or ("ai" if ca.get("kind") == "http" else "adaptive")
            print(f"[arena] 选人方案：1P {ca['name']} → {p1_plan['team_name']}（{' / '.join(plan_order_names(p1_plan))}）[{src}] | "
                  f"2P {cb['name']} → {p2_plan['team_name']}（{' / '.join(plan_order_names(p2_plan))}）[{p2_plan.get('source') or 'ai'}]", flush=True)
            st = env.boot_to_match(two_players=True, p1_plan=p1_plan, p2_plan=p2_plan)
            print(f"[arena] 双人入局+主动选人排序 → {st}（{time.perf_counter() - t0:.1f}s）", flush=True)
            if st != "fighting":
                print("[arena] 没进到对战，跳过本场")
                continue
            p1 = make_player(ca, env, 1, decide_every=args.decide_every)
            p2 = make_player(cb, env, 2, decide_every=args.decide_every)
            res = play_match(env, p1, p2, wins_needed=args.first_to, max_frames_per_round=args.max_frames,
                             log=lambda s: print(s, flush=True))
        finally:
            env.close()
        if res.get("void"):
            print(f"[arena] 本场作废（不计排行）：{res.get('error')}")
            continue
        wname = "平局" if res["winner"] == 0 else (ca["name"] if res["winner"] == 1 else cb["name"])
        print(f"[arena] 结果：{ca['name']} {res['score'][0]} : {res['score'][1]} {cb['name']}  → 胜者：{wname}"
              f"（{res['wall_sec']}s）", flush=True)
        m = lb.record(ca, cb, res)
        if m:
            el = m["elo"]
            print(f"[elo] {ca['name']}: {el['p1_before']:.0f} → {el['p1_after']:.0f}   |   "
                  f"{cb['name']}: {el['p2_before']:.0f} → {el['p2_after']:.0f}", flush=True)
    print(f"\n[arena] 全部对局结束，用时 {time.perf_counter() - t_all:.1f}s\n")
    print(lb.to_markdown())


def cmd_reset(args) -> None:
    if not args.yes:
        print("会清空排行榜（out\\arena\\leaderboard.json/.md），确定请加 --yes")
        return
    for p in (ARENA_DIR / "leaderboard.json", ARENA_DIR / "leaderboard.md"):
        if p.exists():
            p.unlink()
    print("排行榜已清空")


def cmd_show(args) -> None:
    lb = Leaderboard()
    print(lb.to_markdown())


def main() -> None:
    ap = argparse.ArgumentParser(description="AI-Fighter 擂台：模型识别 + AI 对打 Elo 排行榜")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init-builtins", help="登记内置规则 AI（KOF97FBBot，自适应）")
    p.set_defaults(func=cmd_init_builtins)

    p = sub.add_parser("join", help="报名一个 AI（身份=识别出的模型型号，不接受手填 ID/名称）")
    p.add_argument("--kind", choices=["builtin", "http"], default="builtin")
    p.add_argument("--profile", default="adaptive", help="保留兼容；内置 AI 已改为自适应，不再分档位")
    p.add_argument("--base-url", default=None, help="http: OpenAI 兼容 base，如 http://127.0.0.1:7180/v1")
    p.add_argument("--api-key", default=None)
    p.add_argument("--model", default=None, help="接口返回多个模型时选哪一个（必须在 /models 返回列表内）")
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=cmd_join)

    p = sub.add_parser("leave", help="移除报名（历史战绩保留）")
    p.add_argument("--id", required=True)
    p.set_defaults(func=cmd_leave)

    p = sub.add_parser("list", help="看已报名的 AI 与模型识别结果")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("run", help="开打并更新 Elo 排行榜")
    p.add_argument("--a", default=None, help="指定 1P 选手 id（配 --b 打单场）")
    p.add_argument("--b", default=None)
    p.add_argument("--ids", nargs="*", default=None, help="只在这些选手里循环赛")
    p.add_argument("--first-to", type=int, default=2, help="先胜几回合（默认 2）")
    p.add_argument("--double", action="store_true", help="每对交换 1P/2P 再打一场")
    p.add_argument("--decide-every", type=int, default=20, help="HTTP 文本模型每多少帧决策一次")
    p.add_argument("--max-frames", type=int, default=5400, help="单回合帧数上限")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("show", help="看排行榜（out\\arena\\leaderboard.md）")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("reset", help="清空排行榜（需 --yes）")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_reset)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()