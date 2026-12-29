"""一次性迁移：把历史报名/排行榜里的手填 ID、名称改成「识别出的模型型号」唯一身份。

- 内置规则 AI → KOF97FBBot/<档位>
- HTTP AI → 接口识别出的模型型号（优先 chat_model，其次 model_detected）
- 旧数据先备份到 out/arena/backup_before_identity/；迁移后重写 leaderboard.md
"""
from __future__ import annotations

import copy
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_fighter.arena import (  # noqa: E402
    ARENA_DIR, Leaderboard, _load_json, _save_json, canonical_builtin_record, model_status,
)

REG = ARENA_DIR / "contestants.json"
LB = ARENA_DIR / "leaderboard.json"
BACKUP = ARENA_DIR / "backup_before_identity"


def main() -> None:
    reg = _load_json(REG, {"version": 1, "contestants": {}})
    cs = reg.get("contestants") or {}
    BACKUP.mkdir(parents=True, exist_ok=True)
    for p in (REG, LB, ARENA_DIR / "leaderboard.md"):
        dst = BACKUP / p.name
        if p.exists() and not dst.exists():
            shutil.copyfile(p, dst)

    id_map: dict[str, str] = {}
    name_map: dict[str, str] = {}
    new_cs: dict[str, dict] = {}
    for old_id, c in cs.items():
        kind = c.get("kind", "http")
        if kind == "builtin":
            rec = canonical_builtin_record(c.get("profile", "steady"), note=c.get("note", ""))
        else:
            model = (c.get("chat_model") or c.get("model_detected") or "").strip()
            if not model:
                model = old_id
            rec = copy.deepcopy(c)
            rec.update({
                "id": model, "name": model, "kind": "http",
                "declared_model": None, "model_detected": model, "chat_model": model,
                "model_verified": True, "mismatch": False,
            })
        rec["joined_at"] = c.get("joined_at")
        new_cs.setdefault(rec["id"], rec)
        id_map[old_id] = rec["id"]
        name_map[str(c.get("name") or old_id)] = rec["id"]
        name_map[old_id] = rec["id"]
    reg["contestants"] = new_cs
    _save_json(REG, reg)

    lb_raw = _load_json(LB, None)
    if isinstance(lb_raw, dict) and "players" in lb_raw:
        new_players: dict[str, dict] = {}
        for old_id, p in lb_raw["players"].items():
            new_id = id_map.get(old_id, old_id)
            q = copy.deepcopy(p)
            rec = new_cs.get(new_id)
            q["id"] = new_id
            q["name"] = new_id
            q["model"] = new_id if rec is None else (rec.get("model_detected") or new_id)
            q["declared_model"] = None
            q["model_status"] = model_status(rec) if rec else p.get("model_status", "verified")
            if rec is not None and rec.get("kind") == "builtin":
                q["model"] = new_id
            for h in q.get("history", []) or []:
                opp = h.get("opp")
                if opp in name_map:
                    h["opp"] = name_map[opp]
            if new_id in new_players:
                # 同一模型重复身份：不合并统计，保留先出现者
                continue
            new_players[new_id] = q
        for m in lb_raw.get("matches", []) or []:
            for side in ("p1", "p2"):
                old = m.get(side)
                if old in id_map:
                    m[side] = id_map[old]
                    m[f"{side}_name"] = id_map[old]
        lb_raw["players"] = new_players
        _save_json(LB, lb_raw)
        lb = Leaderboard(LB)
        lb.save()
    print("[migrate] 完成：")
    for old, new in id_map.items():
        print(f"  {old}  →  {new}")


if __name__ == "__main__":
    main()