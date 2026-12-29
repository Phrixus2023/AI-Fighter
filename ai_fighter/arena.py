"""AI-Fighter 擂台：AI 报名（模型识别）→ 两两对打 → Elo 排行榜。

解决的问题：多个 AI 通过统一接口「加入」拳皇97 对打，并给它们排名。

一、模型识别（identify_http / join）
  - kind="http"（OpenAI 兼容接口，如本地 llama-server / Yao / 云端 API）：
    报名握手时自动探测真实在服务的模型 id——
      ① GET {base_url}/models → data[].id（llama-server、vLLM、OpenAI 都支持）；
      ② 拿不到列表就发一个 max_tokens=1 的 /chat/completions 探测请求，读响应体里的 `model` 字段。
    再把探测结果和报名时自己声明的 `--model` 比对：一致 → 已核验；不一致 → 标 mismatch（声明≠实际）。
  - kind="builtin"（本项目内置规则 AI，直接走 Python 接口）：没有模型可探测，如实标 builtin / 非大模型。
  - 说明：只靠按键行为反推底层模型是不可靠的（同一模型换个 prompt 差异比换模型还大，且可伪装），
    所以「模型身份」只认真实接口返回的 model 字段；出招频率等只记作「打法指纹」，不作为身份证据。

二、对打（play_match）
  - 统一选手接口：reset(obs) / act(obs) -> (方向, 按键)，每帧两边同时出键 env.step(d1,b1,1,p2=(d2,b2))。
  - 一个 match = 先胜 wins_needed 回合（默认 2，即三局两胜）；每回合双方满血、计时 60s。
  - 回合结束判定：谁 HP 下溢（>HP_MAX）或被扣到 <=0 谁被 KO；时间到比 HP，相同记平局。
  - HTTP 文本模型每 decide_every 帧决策一次，返回动作宏（如 FIREBALL → 236+A 的逐帧指令）。

三、排行榜（Leaderboard）
  - Elo：初始 1500，K=32，平局各 0.5。
  - 存在 out/arena/leaderboard.json，同时导出 out/arena/leaderboard.md（排行表 + 最近对局）。
  - 榜单记录：名字、模型（及核验状态）、Elo、峰值、场次/胜-负-平、回合数、胜率、打法指纹。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from .kof97_fb import GROUND_Y, HP_MAX, KOF97FBBot, KOF97FBEnv, MOVES, mirror_dir

ROOT = Path(__file__).resolve().parent.parent
ARENA_DIR = ROOT / "out" / "arena"


# ===========================================================================
# JSON 读写
# ===========================================================================
def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path: Path, obj: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ===========================================================================
# HTTP 工具 + 模型识别
# ===========================================================================
def _http_json(method: str, url: str, payload: dict | None = None,
               headers: dict | None = None, timeout: float = 15.0) -> tuple[int, Any]:
    data = None
    hdr = {"Accept": "application/json"}
    if headers:
        hdr.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdr.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            try:
                return resp.status, json.loads(raw.decode("utf-8"))
            except Exception:
                return resp.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
            return e.code, json.loads(raw.decode("utf-8"))
        except Exception:
            return e.code, str(e)


def _same_model(declared: str, detected: str) -> bool:
    """声明与探测到的 model 是否算一致：忽略大小写，允许子串（qwen3.5 ↔ qwen3.5-9b-q4）。"""
    d = declared.strip().lower()
    m = detected.strip().lower()
    if not d or not m:
        return False
    return d == m or d in m or m in d


def identify_http(base_url: str, api_key: str | None = None,
                  declared_model: str | None = None, timeout: float = 10.0) -> dict:
    """向 OpenAI 兼容接口探测「实际在服务的模型」。返回识别结果 dict（不抛异常）。"""
    base = base_url.rstrip("/")
    hdr: dict[str, str] = {}
    if api_key:
        hdr["Authorization"] = f"Bearer {api_key}"
    out: dict[str, Any] = {
        "declared_model": declared_model,
        "model_detected": None,
        "detect_method": "未识别",
        "model_verified": False,
        "mismatch": False,
        "available_models": [],
        "detect_error": None,
        "probe_latency_ms": None,
    }
    ids: list[str] = []
    try:
        st, body = _http_json("GET", base + "/models", headers=hdr, timeout=timeout)
        if 200 <= st < 300 and isinstance(body, dict):
            for m in body.get("data", []) or []:
                if isinstance(m, dict) and m.get("id"):
                    ids.append(str(m["id"]))
            if not ids:
                for m in body.get("models", []) or []:
                    if isinstance(m, dict) and (m.get("id") or m.get("name")):
                        ids.append(str(m.get("id") or m.get("name")))
        else:
            out["detect_error"] = f"GET /models → HTTP {st}"
    except Exception as e:  # noqa: BLE001
        out["detect_error"] = f"GET /models 失败: {e}"
    out["available_models"] = ids

    if ids:
        out["detect_method"] = "GET /models"
        if declared_model:
            hit = None
            d = declared_model.strip().lower()
            for i in ids:
                if i.lower() == d:
                    hit = i
                    break
            if hit is None:
                for i in ids:
                    if d in i.lower() or i.lower() in d:
                        hit = i
                        break
            out["model_detected"] = hit or ids[0]
            out["model_verified"] = hit is not None
            out["mismatch"] = hit is None
        else:
            out["model_detected"] = ids[0] if len(ids) == 1 else ("、".join(ids[:4]) + (" …" if len(ids) > 4 else ""))
            out["model_verified"] = True
        return out

    # 兜底：发一个 1-token 的 chat 请求，读响应体里的 model 字段
    probe_model = declared_model or "default"
    t0 = time.perf_counter()
    try:
        st, body = _http_json(
            "POST", base + "/chat/completions",
            {"model": probe_model, "messages": [{"role": "user", "content": "ping"}],
             "max_tokens": 1, "temperature": 0},
            headers=hdr, timeout=max(timeout, 20.0))
        out["probe_latency_ms"] = round((time.perf_counter() - t0) * 1000)
        if 200 <= st < 300 and isinstance(body, dict):
            m = body.get("model")
            if m:
                m = str(m)
                out["model_detected"] = m
                out["detect_method"] = "chat.completions 响应 model 字段"
                if declared_model:
                    ok = _same_model(declared_model, m)
                    out["model_verified"] = ok
                    out["mismatch"] = not ok
                else:
                    out["model_verified"] = True
            else:
                out["detect_error"] = (out["detect_error"] or "") + "；chat 响应无 model 字段"
        else:
            msg = body.get("error") if isinstance(body, dict) else body
            out["detect_error"] = f"{out['detect_error'] or ''}；chat 探测 → HTTP {st}: {msg}"
    except Exception as e:  # noqa: BLE001
        out["detect_error"] = (out["detect_error"] or "") + f"；chat 探测失败: {e}"
    return out


def model_status(rec: dict) -> str:
    """把识别结果折叠成榜单徽标用的状态。"""
    if rec.get("kind") == "builtin":
        return "builtin"
    if rec.get("model_verified") and not rec.get("mismatch"):
        return "verified"
    if rec.get("mismatch"):
        return "mismatch"
    return "declared_only"


STATUS_LABEL = {
    "verified": "✅ 接口核验",
    "mismatch": "⚠️ 声明≠接口",
    "declared_only": "📝 仅声明",
    "builtin": "🤖 内置规则",
}


# ===========================================================================
# 身份规则：AI 不允许自己起 ID / 名字，身份只能是「接口识别出的模型名称/型号」
# ===========================================================================
def builtin_model_id(profile: str = "adaptive") -> str:
    """内置规则 AI 的自动身份（唯一的本地规则基准，自适应打法，不再分档位）。"""
    return "KOF97FBBot"


def pick_http_model(info: dict, model: str | None = None, index: int | None = None) -> str:
    """从 identify_http 的结果里挑选接口实际返回的模型名（不允许手填一个接口没有的名字）。"""
    avail = [str(x) for x in (info.get("available_models") or [])]
    if avail:
        if model is not None:
            if model in avail:
                return model
            raise ValueError(f"模型必须是接口 /models 返回列表中的之一：{', '.join(avail[:8])}")
        if index is not None:
            if 0 <= int(index) < len(avail):
                return avail[int(index)]
            raise ValueError("模型序号超出接口返回列表范围")
        return avail[0]
    det = str(info.get("model_detected") or "").strip()
    if det and "、" not in det and "…" not in det:
        if model is not None and model != det:
            raise ValueError(f"接口没有返回模型列表，只识别到 {det}，不能用其他名字")
        return det
    raise ValueError("接口没有返回可用的模型名称（GET /models 与 chat 响应都没有 model），无法识别身份")


def canonical_builtin_record(profile: str = "adaptive", note: str = "") -> dict:
    """内置规则 AI 的登记记录：唯一身份 KOF97FBBot（自适应打法，不再分档位）。"""
    mid = builtin_model_id(profile)
    return {
        "id": mid, "name": mid, "kind": "builtin", "profile": "adaptive",
        "declared_model": None, "model_detected": mid,
        "detect_method": "builtin（内置规则引擎，非大模型）",
        "model_verified": True, "mismatch": False,
        "available_models": [], "detect_error": None, "chat_model": None,
        "note": note or "内置规则 AI · 自适应打法（非大模型）",
    }


def canonical_http_record(base_url: str, api_key: str | None, info: dict,
                          model: str | None = None) -> dict:
    """HTTP AI 的报名记录：先用 pick_http_model 拿接口识别出的型号，再以它作为唯一身份。"""
    mid = pick_http_model(info, model)
    rec = {
        "id": mid, "name": mid, "kind": "http", "profile": None,
        "base_url": base_url.rstrip("/"), "api_key": api_key or None,
        "declared_model": None,
        "model_detected": mid, "chat_model": mid,
        "model_verified": True, "mismatch": False,
        "detect_method": info.get("detect_method") or "接口识别",
        "available_models": list(info.get("available_models") or []),
        "detect_error": None,
        "probe_latency_ms": info.get("probe_latency_ms"),
    }
    return rec


def choose_http_plan(base_url: str, api_key: str | None, model: str,
                     taken=None, timeout: float = 15.0, temperature: float = 0.7,
                     max_tokens: int = 48) -> dict:
    """HTTP AI 的赛前自由选人：把 27 人名单发给模型，让它自己选 3 人并排好出场顺序。

    返回 plan（picks 按出场顺序，order=[0,1,2]）。模型不可用/输出解析失败时回退到按模型名
    稳定散列到一支经典队伍（source='fallback'，error 记录原因），保证比赛能继续。
    """
    from .kof97_fb import ROSTER_CN, ROSTER_EN, TEAMS, TEAM_ORDER, plan_from
    taken = {int(x) for x in (taken or [])}
    avail = [i for i in range(27) if i not in taken]
    roster_txt = "，".join(f"{i}:{ROSTER_CN[i]}({ROSTER_EN[i]})" for i in avail)
    teams_txt = "；".join(f"{t['name']}={','.join(str(i) for i in t['picks'])}" for t in TEAMS.values())

    def fallback(reason: str) -> dict:
        h = 0
        for ch in str(model or "x"):
            h = (h * 131 + ord(ch)) & 0xFFFFFFFF
        plan = plan_from(TEAM_ORDER[h % len(TEAM_ORDER)], taken=taken)
        plan["source"] = "fallback"
        plan["error"] = reason
        return plan

    if len(avail) < 3:
        return fallback("对手已占角色过多，剩余角色不足 3 个")
    sys_prompt = ("你在《拳皇97》的选人界面。请自己选择 3 名角色并决定出场顺序（先锋→次锋→大将），"
                  "不能选对手已占用的角色。只回复 JSON 数组，例如 [3,4,8]，数字是角色编号，按出场顺序排列，不要解释。")
    user_prompt = f"可用角色（编号:中文(英文)）：{roster_txt}。经典队伍参考：{teams_txt}。请选 3 人并排好出场顺序："
    hdr = {"Content-Type": "application/json"}
    if api_key:
        hdr["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": sys_prompt},
                     {"role": "user", "content": user_prompt}],
        "temperature": temperature, "max_tokens": max_tokens,
    }
    try:
        status, body = _http_json("POST", base_url.rstrip("/") + "/chat/completions",
                                  payload, headers=hdr, timeout=timeout)
        if status != 200:
            return fallback(f"HTTP {status}")
        content = body["choices"][0]["message"]["content"] or ""
    except Exception as e:  # noqa: BLE001
        return fallback(str(e)[:80])
    picks: list[int] = []
    for m in re.findall(r"\d+", content):
        idx = int(m)
        if idx in avail and idx not in picks:
            picks.append(idx)
        if len(picks) == 3:
            break
    if len(picks) < 3:
        # 兼容模型回复中文/英文角色名：按在回复中出现的先后顺序提取
        hits = []
        low = content.lower()
        for i in avail:
            for nm in (ROSTER_CN[i], ROSTER_EN[i]):
                pos = low.find(nm.lower())
                if pos >= 0:
                    hits.append((pos, i))
                    break
        for _, i in sorted(hits):
            if i not in picks:
                picks.append(i)
            if len(picks) == 3:
                break
    if len(picks) == 3:
        return {"team": "custom", "team_name": "AI自选", "picks": picks, "order": [0, 1, 2],
                "source": "ai", "raw": content.strip()[:80]}
    return fallback(f"模型回复不含 3 个合法角色：{content.strip()[:40]!r}")


# ===========================================================================
# 选手（统一接口：reset(obs) / act(obs) -> (方向, 按键)）
# ===========================================================================
class PlayerUnavailable(RuntimeError):
    """外部 AI 连续失败（连不上 / 一直返回垃圾）→ 本场作废，不计入排行。"""


class BotPlayer:
    """内置规则 AI（KOF97FBBot，自适应打法，不再是固定档位）。"""

    def __init__(self, env: KOF97FBEnv, side: int, profile: str = "adaptive") -> None:
        self.bot = KOF97FBBot(env, side=side, profile=profile if profile else "adaptive")
        self.side = side

    def reset(self, obs: dict | None = None) -> None:
        self.bot.reset(obs)

    def act(self, obs: dict) -> tuple[int, str]:
        return self.bot.next_input(obs)


# --------------------------------------------------------------------------- HTTP 文本模型
SYSTEM_PROMPT = (
    "你在玩街机格斗游戏《拳皇97》。每回合只能从下列动作里选 1 个，只回复英文动作名，不要解释：\n"
    "APPROACH 走近 | RETREAT 后退 | BLOCK 拉后防御 | WAIT 原地站 | JUMP_IN 跳入重拳 | "
    "CROUCH_A 下蹲轻拳 | HEAVY_KICK 重腿 | FIREBALL 气功波(236+A) | DRAGON 升龙(623+C) | SPIN 旋风腿(214+D)"
)
ACTIONS = ("APPROACH", "RETREAT", "BLOCK", "WAIT", "JUMP_IN", "CROUCH_A", "HEAVY_KICK",
           "FIREBALL", "DRAGON", "SPIN")
_ACT_RE = re.compile(r"\b(" + "|".join(sorted(ACTIONS, key=len, reverse=True)) + r")\b")
_CN_MAP = {
    "走近": "APPROACH", "靠近": "APPROACH", "后退": "RETREAT", "防御": "BLOCK", "防守": "BLOCK",
    "等待": "WAIT", "原地": "WAIT", "跳入": "JUMP_IN", "轻拳": "CROUCH_A", "重腿": "HEAVY_KICK",
    "气功波": "FIREBALL", "升龙": "DRAGON", "旋风腿": "SPIN",
}


def parse_action(text: str) -> tuple[str, bool]:
    """从模型回复里抽动作名 → (动作, 是否解析成功)。解析失败兜底 APPROACH。"""
    if not text:
        return "APPROACH", False
    up = str(text).upper()
    m = _ACT_RE.search(up)
    if m:
        return m.group(1), True
    # 容忍下划线/空格差异：JUMP IN / CROUCH A
    for a in ACTIONS:
        if a in up or a.replace("_", " ") in up or a.replace("_", "") in up.replace(" ", "").replace("_", ""):
            return a, True
    for cn, a in _CN_MAP.items():
        if cn in str(text):
            return a, True
    return "APPROACH", False


class HttpChatPlayer:
    """通过 OpenAI 兼容 /chat/completions 接口接入的文本模型选手。

    - 每 decide_every 帧（默认 20 帧≈0.34s 游戏时间）问一次模型，模型只回一个动作名；
    - 动作 → 逐帧指令宏（必杀按 MOVES 的指令帧序列，并按当前朝向镜像 236↔214）；
    - 宏放完后的剩余帧原地站（5, ""）；HTTP 是同步阻塞的，等待期间游戏帧不前进（双方都停，公平）。
    """

    def __init__(self, side: int, base_url: str, api_key: str | None, model: str,
                 decide_every: int = 20, temperature: float = 0.2, max_tokens: int = 8,
                 timeout: float = 45.0) -> None:
        self.side = side
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.decide_every = max(1, int(decide_every))
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        # 整场累计统计（reset 不清零，供比赛报告用）
        self.calls = 0
        self.lat_ms: list[float] = []
        self.errors = 0
        self.parse_miss = 0
        self.specials = {"fireball": 0, "dragon": 0, "spin": 0}
        self.last_action = ""
        self._consec_fail = 0
        self._reset_round()

    def _reset_round(self) -> None:
        self.cycle = 0
        self.macro: list[tuple[int, str]] = []
        self.mi = 0

    def reset(self, obs: dict | None = None) -> None:
        self._reset_round()

    # ---- 观测镜像（side=2 时换成我方视角）
    def view(self, o: dict) -> dict:
        if self.side == 1:
            return o
        return {
            "p1_hp": o["p2_hp"], "p2_hp": o["p1_hp"],
            "p1_x": o["p2_x"], "p1_y": o["p2_y"], "p2_x": o["p1_x"], "p2_y": o["p1_y"],
            "timer": o["timer"], "dx": o["p1_x"] - o["p2_x"],
        }

    def build_prompt(self, v: dict) -> str:
        dx = v["p2_x"] - v["p1_x"]
        dist = abs(dx)
        side_txt = "右侧" if dx > 0 else "左侧"
        my_pos = "地面" if v["p1_y"] >= GROUND_Y else "空中"
        opp_pos = "地面" if v["p2_y"] >= GROUND_Y else "空中"
        return (f"my_hp={v['p1_hp']} opp_hp={v['p2_hp']} dist={dist} timer={v['timer']} "
                f"对手在我{side_txt} 我在{my_pos} 对手在{opp_pos}。选一个动作：")

    def _ask(self, v: dict) -> str:
        hdr = {"Content-Type": "application/json"}
        if self.api_key:
            hdr["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": self.build_prompt(v)}],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        t0 = time.perf_counter()
        try:
            st, body = _http_json("POST", self.base_url + "/chat/completions", payload,
                                  headers=hdr, timeout=self.timeout)
            if not (200 <= st < 300) or not isinstance(body, dict):
                raise RuntimeError(f"HTTP {st}: {str(body)[:120]}")
            txt = body["choices"][0]["message"]["content"]
            act, ok = parse_action(txt or "")
            self.calls += 1
            if not ok:
                self.parse_miss += 1
            _sp = {"FIREBALL": "fireball", "DRAGON": "dragon", "SPIN": "spin"}.get(act)
            if _sp:
                self.specials[_sp] += 1
            self.lat_ms.append((time.perf_counter() - t0) * 1000)
            self._consec_fail = 0
            return act
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            self._consec_fail += 1
            if self._consec_fail >= 3:
                raise PlayerUnavailable(f"HTTP AI {self.model} 连续 {self._consec_fail} 次失败: {e}") from e
            return "WAIT"

    def macro_for(self, action: str, v: dict) -> list[tuple[int, str]]:
        dx = v["p2_x"] - v["p1_x"]
        toward = 6 if dx > 0 else 4
        away = 4 if dx > 0 else 6
        E = self.decide_every
        if action == "APPROACH":
            return [(toward, "")] * E
        if action in ("RETREAT", "BLOCK"):
            return [(away, "")] * E
        if action == "JUMP_IN":
            return [(9 if dx > 0 else 7, "C")] * 4
        if action == "CROUCH_A":
            return [(2, "")] * 2 + [(2, "A")] * 3
        if action == "HEAVY_KICK":
            return [(toward, "D")] * 4
        if action in ("FIREBALL", "DRAGON", "SPIN"):
            seq = list(MOVES[{"FIREBALL": "fireball", "DRAGON": "dragon", "SPIN": "spin"}[action]]["seq"])
            if dx < 0:
                seq = [(mirror_dir(d), b) for d, b in seq]
            return seq
        return []          # WAIT

    def act(self, obs: dict) -> tuple[int, str]:
        v = self.view(obs)
        if self.cycle == 0 and self.mi >= len(self.macro) and obs.get("timer") is not None:
            action = self._ask(v)
            self.last_action = action
            self.macro = self.macro_for(action, v)
            self.mi = 0
        self.cycle += 1
        if self.cycle >= self.decide_every:
            self.cycle = 0
        if self.mi < len(self.macro):
            d, b = self.macro[self.mi]
            self.mi += 1
            return d, b
        return 5, ""

    def fingerprint_extra(self) -> dict:
        avg = round(sum(self.lat_ms) / len(self.lat_ms)) if self.lat_ms else None
        return {"specials": dict(self.specials), "decisions": self.calls, "decision_ms": avg,
                "errors": self.errors, "parse_miss": self.parse_miss}


def make_player(rec: dict, env: KOF97FBEnv, side: int, decide_every: int = 20) -> Any:
    if rec.get("kind") == "builtin":
        return BotPlayer(env, side, rec.get("profile", "adaptive") or "adaptive")
    if rec.get("kind") == "http":
        model = rec.get("chat_model") or rec.get("declared_model") or rec.get("model_detected")
        return HttpChatPlayer(side, rec["base_url"], rec.get("api_key"), model, decide_every=decide_every)
    raise ValueError(f"未知选手类型: {rec.get('kind')}")


# ===========================================================================
# 对打
# ===========================================================================
def judge_round(o: dict, ended: str | None) -> tuple[int, str]:
    """回合一结束时的判胜 → (胜者 1/2/0=平, 结束方式)。"""
    a_ko = o["p1_hp"] <= 0 or o["p1_hp"] > HP_MAX
    b_ko = o["p2_hp"] <= 0 or o["p2_hp"] > HP_MAX
    if a_ko and b_ko:
        return 0, "double_ko"
    if a_ko:
        return 2, "ko"
    if b_ko:
        return 1, "ko"
    # 时间到 / 超时：比剩余血量
    if o["p1_hp"] > o["p2_hp"]:
        return 1, "timeover"
    if o["p2_hp"] > o["p1_hp"]:
        return 2, "timeover"
    return 0, "timeover"


def _wait_live(env: KOF97FBEnv, max_wait: int = 900) -> dict | None:
    """等到「双方满血、计时刚离开 60 开始走」——下一回合真正开打的时刻。"""
    for _ in range(max_wait):
        o = env.obs()
        if (env.round_state(o) == "fighting" and o["p1_hp"] == HP_MAX and o["p2_hp"] == HP_MAX
                and o["timer"] == 60):
            for _ in range(600):                    # READY 定格 → 等计时开始掉
                env.step(5, "", 1, p2=(5, ""))
                o = env.obs()
                if (env.round_state(o) == "fighting" and o["timer"] is not None and o["timer"] != 60
                        and o["p1_hp"] <= HP_MAX and o["p2_hp"] <= HP_MAX):
                    return o
        else:
            env.step(5, "", 1, p2=(5, ""))
    return None


def play_match(env: KOF97FBEnv, p1: Any, p2: Any, wins_needed: int = 2,
               max_frames_per_round: int = 5400, log=print) -> dict:
    """两个选手打一场（先胜 wins_needed 回合）。env 需已 boot_to_match()。"""
    t_wall0 = time.perf_counter()
    rounds: list[dict] = []
    wins = {1: 0, 2: 0}
    moves_total = {"1": {}, "2": {}}
    fp = {"1": {"frames": 0, "active": 0, "jumps": 0, "_air": False},
          "2": {"frames": 0, "active": 0, "jumps": 0, "_air": False}}
    max_rounds = max(1, 2 * wins_needed - 1)
    void = False
    err = None

    while wins[1] < wins_needed and wins[2] < wins_needed and len(rounds) < max_rounds:
        o = _wait_live(env)
        if o is None:
            log("[arena] 等不到下一回合开打，提前结束")
            break
        try:
            p1.reset(o)
            p2.reset(o)
        except Exception as e:  # noqa: BLE001
            void, err = True, f"reset 失败: {e}"
            break
        f = 0
        ended: str | None = None
        while f < max_frames_per_round:
            o = env.obs()
            rs = env.round_state(o)
            if rs != "fighting":
                ended = rs
                break
            try:
                d1, b1 = p1.act(o)
                d2, b2 = p2.act(o)
            except PlayerUnavailable as e:
                void, err = True, str(e)
                break
            env.step(d1, b1, 1, p2=(d2, b2))
            # ---- 打法指纹
            for side, d, b in ((1, d1, b1), (2, d2, b2)):
                g = fp[str(side)]
                g["frames"] += 1
                if d != 5 or b:
                    g["active"] += 1
                y = o["p1_y"] if side == 1 else o["p2_y"]
                if y < GROUND_Y - 2:
                    if not g["_air"]:
                        g["jumps"] += 1
                        g["_air"] = True
                else:
                    g["_air"] = False
            f += 1
        if void:
            break
        o = env.obs()
        if ended is None:
            ended = "timeout"
        winner, how = judge_round(o, ended)
        if winner:
            wins[winner] += 1
        rounds.append({"n": len(rounds) + 1, "winner": winner, "how": how, "frames": f,
                       "hp": [o["p1_hp"], o["p2_hp"]], "timer": o["timer"]})
        # 累计本回合各选手的必杀次数（bot.reset 每回合清零 move_count）
        for side, player in ((1, p1), (2, p2)):
            bot = getattr(player, "bot", None)
            if bot is not None:
                mt = moves_total[str(side)]
                for k, v in bot.move_count.items():
                    mt[k] = mt.get(k, 0) + int(v)
        log(f"[arena] 第 {len(rounds)} 回合：{'平局' if winner == 0 else f'{winner}P 胜'}（{how}，{f} 帧，HP {o['p1_hp']}:{o['p2_hp']}）"
            f" → 大比分 {wins[1]}:{wins[2]}")

    wall = time.perf_counter() - t_wall0
    result: dict[str, Any] = {
        "void": void, "error": err, "winner": 0, "score": [wins[1], wins[2]],
        "rounds": rounds, "wall_sec": round(wall, 2), "first_to": wins_needed,
    }
    if not void:
        if wins[1] > wins[2]:
            result["winner"] = 1
        elif wins[2] > wins[1]:
            result["winner"] = 2
        else:
            result["winner"] = 0
    # ---- 整理指纹
    fingers = {}
    for side, player in ((1, p1), (2, p2)):
        g = fp[str(side)]
        frames = max(1, g["frames"])
        extra = player.fingerprint_extra() if hasattr(player, "fingerprint_extra") else {}
        if not hasattr(player, "fingerprint_extra") and moves_total[str(side)]:
            extra = {"specials": dict(moves_total[str(side)])}
        sp = extra.get("specials")
        fingers[str(side)] = {
            "frames": g["frames"],
            "inputs_per_min": round(g["active"] / frames * 3600),
            "jumps_per_min": round(g["jumps"] / frames * 3600),
            "specials": sp,
            "specials_per_min": round(sum(sp.values()) / frames * 3600) if sp else None,
            **{k: v for k, v in extra.items() if k != "specials"},
        }
    result["fingerprint"] = fingers
    return result


# ===========================================================================
# Elo 排行榜
# ===========================================================================
def expected_score(ra: float, rb: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rb - ra) / 400.0))


class Leaderboard:
    def __init__(self, path: str | Path | None = None, k: float = 32.0) -> None:
        self.path = Path(path) if path else ARENA_DIR / "leaderboard.json"
        self.md_path = self.path.with_suffix(".md")
        data = _load_json(self.path, None)
        if not isinstance(data, dict) or "players" not in data:
            data = {"version": 1, "updated": None, "k": k, "players": {}, "matches": []}
        self.data = data
        self.k = float(data.get("k", k))

    @property
    def players(self) -> dict:
        return self.data["players"]

    def ensure_player(self, rec: dict) -> dict:
        pid = rec["id"]
        p = self.players.get(pid)
        if p is None:
            p = {
                "id": pid, "name": rec.get("name", pid), "kind": rec.get("kind"),
                "model": rec.get("model_detected") or rec.get("model") or "?",
                "model_status": model_status(rec),
                "declared_model": rec.get("declared_model"),
                "detect_method": rec.get("detect_method"),
                "elo": 1500.0, "peak_elo": 1500.0,
                "matches": 0, "wins": 0, "losses": 0, "draws": 0,
                "rounds_won": 0, "rounds_lost": 0,
                "last_played": None, "fingerprint": None, "history": [],
            }
            self.players[pid] = p
        else:
            p["name"] = rec.get("name", p.get("name", pid))
            p["kind"] = rec.get("kind", p.get("kind"))
            p["model"] = rec.get("model_detected") or rec.get("model") or p.get("model", "?")
            p["model_status"] = model_status(rec)
            p["declared_model"] = rec.get("declared_model")
            p["detect_method"] = rec.get("detect_method")
        return p

    def record(self, rec_a: dict, rec_b: dict, result: dict, log=print) -> dict | None:
        if result.get("void"):
            return None
        pa = self.ensure_player(rec_a)
        pb = self.ensure_player(rec_b)
        ra, rb = float(pa["elo"]), float(pb["elo"])
        w = result["winner"]
        sa = 1.0 if w == 1 else (0.0 if w == 2 else 0.5)
        ea = expected_score(ra, rb)
        ra2 = ra + self.k * (sa - ea)
        rb2 = rb + self.k * ((1.0 - sa) - (1.0 - ea))
        ts = _now()
        score = result["score"]
        for p, before, after, res, opp, s_rw, s_rl in (
                (pa, ra, ra2, ("胜" if w == 1 else "负" if w == 2 else "平"), pb, score[0], score[1]),
                (pb, rb, rb2, ("胜" if w == 2 else "负" if w == 1 else "平"), pa, score[1], score[0])):
            p["elo"] = round(after, 1)
            p["peak_elo"] = round(max(float(p.get("peak_elo", 1500.0)), p["elo"]), 1)
            p["matches"] = int(p.get("matches", 0)) + 1
            if res == "胜":
                p["wins"] = int(p.get("wins", 0)) + 1
            elif res == "负":
                p["losses"] = int(p.get("losses", 0)) + 1
            else:
                p["draws"] = int(p.get("draws", 0)) + 1
            p["rounds_won"] = int(p.get("rounds_won", 0)) + int(s_rw)
            p["rounds_lost"] = int(p.get("rounds_lost", 0)) + int(s_rl)
            p["last_played"] = ts
            fp = result.get("fingerprint", {})
            my_fp = fp.get("1" if p is pa else "2")
            if my_fp:
                p["fingerprint"] = {k: v for k, v in my_fp.items() if k != "frames"}
            hist = p.setdefault("history", [])
            hist.append({"date": ts, "opp": opp["name"], "result": res,
                         "score": [s_rw, s_rl], "elo_before": round(before, 1), "elo_after": p["elo"]})
            del hist[:-20]

        match = {
            "date": ts, "p1": pa["id"], "p2": pb["id"],
            "p1_name": pa["name"], "p2_name": pb["name"],
            "winner": w, "score": score, "rounds": result["rounds"],
            "first_to": result.get("first_to"),
            "wall_sec": result.get("wall_sec"),
            "elo": {"p1_before": round(ra, 1), "p1_after": pa["elo"],
                    "p2_before": round(rb, 1), "p2_after": pb["elo"]},
            "fingerprint": result.get("fingerprint"),
        }
        self.data.setdefault("matches", []).append(match)
        self.data["last_first_to"] = result.get("first_to") or self.data.get("last_first_to", 2)
        self.data["updated"] = ts
        self.save()
        return match

    # ------------------------------------------------------------------ 展示
    def ranking(self) -> list[dict]:
        ps = list(self.players.values())
        ps.sort(key=lambda p: (-float(p.get("elo", 1500.0)), -int(p.get("matches", 0)),
                               -int(p.get("wins", 0)), p.get("name", "")))
        return ps

    @staticmethod
    def _fingerprint_text(fp: dict | None) -> str:
        if not fp:
            return "—"
        parts = []
        if fp.get("inputs_per_min") is not None:
            parts.append(f"输入 {fp['inputs_per_min']}/分")
        if fp.get("jumps_per_min") is not None:
            parts.append(f"跳 {fp['jumps_per_min']}/分")
        if fp.get("specials_per_min") is not None:
            parts.append(f"必杀 {fp['specials_per_min']}/分")
        if fp.get("decision_ms"):
            parts.append(f"决策 {fp['decision_ms']}ms")
        return " · ".join(parts) or "—"

    def to_markdown(self) -> str:
        ps = self.ranking()
        lines = [
            "# AI-Fighter · 拳皇97 AI 擂台排行榜",
            "",
            f"更新：{self.data.get('updated') or '（暂无对局）'} · 计分：Elo（K={int(self.k)}，初始 1500）· "
            f"赛制：先胜 {self.data.get('last_first_to', 2)} 回合",
            "",
            "| 排名 | AI 身份（模型型号） | 模型（核验状态） | Elo | 峰值 | 场次 | 胜-负-平 | 回合(胜:负) | 胜率 | 打法指纹 |",
            "|---:|---|---|---:|---:|---:|---|---:|---:|---|",
        ]
        for i, p in enumerate(ps, 1):
            m = int(p.get("matches", 0))
            w, l, d = int(p.get("wins", 0)), int(p.get("losses", 0)), int(p.get("draws", 0))
            wr = f"{(w + 0.5 * d) / m * 100:.0f}%" if m else "—"
            badge = STATUS_LABEL.get(p.get("model_status", ""), p.get("model_status", ""))
            model_cell = f"{p.get('model', '?')} · {badge}"
            lines.append(
                f"| {i} | `{p['id']}` | {model_cell} | {p.get('elo', 1500):.0f} | "
                f"{p.get('peak_elo', 1500):.0f} | {m} | {w}-{l}-{d} | "
                f"{int(p.get('rounds_won', 0))}:{int(p.get('rounds_lost', 0))} | {wr} | "
                f"{self._fingerprint_text(p.get('fingerprint'))} |")
        if not ps:
            lines.append("| — | （还没有 AI 报名） | — | — | — | — | — | — | — | — |")
        lines += [
            "",
            "**身份规则**：AI 不允许手填 ID / 名称——HTTP AI 身份 = 接口返回并选中的 `model` 型号"
            "（✅ 接口核验）；内置规则 AI 身份固定为 `KOF97FBBot`（🤖 内置自适应规则引擎，非大模型）。"
            "模型身份只认接口返回的 `model` 字段——纯靠按键行为反推模型不可靠；「打法指纹」只是统计特征，不作身份证据。",
        ]
        recent = list(reversed(self.data.get("matches", [])))[:10]
        if recent:
            lines += ["", "## 最近对局", "", "| 时间 | 对阵（1P vs 2P） | 回合比分 | 胜者 | Elo 变化 |", "|---|---|---|---|---|"]
            for m in recent:
                wname = "平局" if m["winner"] == 0 else m.get(f"p{m['winner']}_name", "?")
                el = m.get("elo", {})
                lines.append(
                    f"| {m['date']} | {m.get('p1_name', m['p1'])} vs {m.get('p2_name', m['p2'])} | "
                    f"{m['score'][0]}:{m['score'][1]} | {wname} | "
                    f"{el.get('p1_before', 0):.0f}→{el.get('p1_after', 0):.0f} / "
                    f"{el.get('p2_before', 0):.0f}→{el.get('p2_after', 0):.0f} |")
        return "\n".join(lines) + "\n"

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _save_json(self.path, self.data)
        self.md_path.write_text(self.to_markdown(), encoding="utf-8")