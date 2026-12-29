"""迁移到「单一内置自适应 AI」身份：归档旧三档榜单，重建只含 KOF97FBBot 的新榜单。

旧数据复制到 out/arena/archive_before_adaptive/（不删除）；新 contestants.json 只有 KOF97FBBot，
leaderboard.json / leaderboard.md 重新生成。HTTP 模型在下次实际使用/开打时自动登记。
"""
from __future__ import annotations

import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_fighter.arena import ARENA_DIR, Leaderboard, canonical_builtin_record, _save_json  # noqa: E402

REG = ARENA_DIR / "contestants.json"
LB_JSON = ARENA_DIR / "leaderboard.json"
LB_MD = ARENA_DIR / "leaderboard.md"
ARCHIVE = ARENA_DIR / "archive_before_adaptive"
NOTE = "内置规则 AI · 自适应打法：自己选队，按战局切换稳健/压制/游斗（非大模型）"


def main() -> None:
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for p in (REG, LB_JSON, LB_MD):
        if p.exists():
            dst = ARCHIVE / p.name
            if not dst.exists():
                shutil.copy2(p, dst)
                print(f"[archive] {p.name} -> {dst.relative_to(ROOT)}")
            else:
                print(f"[archive] 已存在，保留原归档 {dst.relative_to(ROOT)}")
    rec = canonical_builtin_record("adaptive", note=NOTE)
    rec["joined_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    registry = {"version": 1, "contestants": {rec["id"]: rec}}
    _save_json(REG, registry)
    # 新排行榜：内存里重置为干净数据后覆盖写回（旧文件已归档）
    lb = Leaderboard()
    lb.data = {"version": 1, "updated": None, "k": lb.k, "players": {}, "matches": []}
    lb.ensure_player(rec)
    lb.save()
    print(f"[migrate] 新身份池：{list(registry['contestants'])}")
    print(lb.to_markdown())


if __name__ == "__main__":
    main()