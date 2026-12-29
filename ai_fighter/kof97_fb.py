"""KOF97 @ FBNeo libretro（无头、帧级白盒）：68K RAM 逐帧读 + 逐帧输入。

neogeo.zip BIOS 到位后，FBNeo 内核可以无头跑 kof97（约 500-600 fps，实机 8-10 倍），
每帧都能读 68K 工作 RAM（RETRO_MEMORY_SYSTEM_RAM，64KB），也能随时存/读即时存档。

**FBNeo 的 RAM 偏移和 NeoGeoLauncher 的 NGLSTATE 快照不一样**（两份内存排布差 ~0x71-0x73），
下面地址是 2026-12-28 在 FBNeo 上重新实测的（大端）：

    | 68K 地址 | 含义 | 验证 |
    |---|---|---|
    | 0x108238 | P1 HP（**单字节**，满血 103；0x108237 是别的标志，别按 u16 读） | 103→99→95 与截图血条一致 |
    | 0x108438 | P2 HP（单字节） | 同上 |
    | 0x108117 / 0x108125 | P1 世界 X / Y（地面 216） | 与截图位置一致 |
    | 0x108317 / 0x108325 | P2 世界 X / Y | 同上 |
    | 0x108123 / 0x108323 | P1 / P2 屏幕 X | 镜头 X = 世界 X − 屏幕 X |
    | 0x10A83B | 回合倒计时 BCD 秒（0x45 = 45s） | 截图 45 ↔ RAM 0x45，逐秒递减 |
    | 0x10A83A | 秒内倒计帧 | 每 60 帧减 ~10 |

**FBNeo MVS 菜单流程（实测）**：开机 ~2750 帧到 "INSERT COIN" 标题
→ 投币（SELECT）→ 等 60 帧 → START → INFO 教学页 → A → SELECT FROM TWO MODES（ADVANCED/EXTRA）
→ A → MEMBER SELECT（选人，倒计时 ~15s，不操作会随机组队）→ ORDER SELECT（~5s）
→ VS 画面 → 开打（ROUND 1，双方 HP=103、计时 60s）。
"""
from __future__ import annotations

import random
import time
from pathlib import Path

import numpy as np

from .neogeo import NeoGeoEnv, pad_mask

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "out" / "kof97_fb"

# FBNeo 下的 KOF97 68K RAM 字段（大端）
FIELDS = {
    "p1_hp": 0x108238,   # 单字节血量（0x108237 是另一个标志位，别用 u16）
    "p2_hp": 0x108438,
    "p1_x": 0x108117,
    "p1_y": 0x108125,
    "p2_x": 0x108317,
    "p2_y": 0x108325,
    "p1_screen_x": 0x108123,
    "p2_screen_x": 0x108323,
    "timer": 0x10A83B,      # BCD 秒
}
HP_MAX = 103
GROUND_Y = 216


class KOF97FBEnv:
    """KOF97 on FBNeo：逐帧读 RAM + 逐帧输入 + 即时存档。"""

    def __init__(self, out_dir: str | Path | None = None, rom_path: str | Path | None = None,
                 system_dir: str | Path | None = None, **env_kwargs) -> None:
        if rom_path is not None:
            from .cartridge import bios_dir_for
            rp = Path(rom_path)
            if not rp.is_file():
                raise FileNotFoundError(f"找不到 KOF97 ROM：{rp}")
            self.env = NeoGeoEnv(rp, system_dir=Path(system_dir) if system_dir else bios_dir_for(rp),
                                 save_dir=env_kwargs.pop("save_dir", ROOT / "saves"), **env_kwargs)
        else:
            self.env = NeoGeoEnv.for_game("kof97", **env_kwargs)
        self.out_dir = Path(out_dir) if out_dir else OUT_DIR
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self._offs = {k: v - 0x100000 for k, v in FIELDS.items()}
        self._base = self.env._core.memory()[0] if False else None  # noqa: F841

    # ------------------------------------------------------------------ 基础
    @property
    def frame_no(self) -> int:
        return int(self.env.core.frames_run)

    def close(self) -> None:
        self.env.close()

    def __enter__(self) -> "KOF97FBEnv":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ 读 RAM
    def obs(self) -> dict:
        """一帧的 68K RAM 观测：血量 / 坐标 / 镜头 / 计时。"""
        ram = self.env.ram()
        o = self._offs
        p1_hp = int(ram[o["p1_hp"]])
        p2_hp = int(ram[o["p2_hp"]])
        p1_x = (int(ram[o["p1_x"]]) << 8) | int(ram[o["p1_x"] + 1])
        p2_x = (int(ram[o["p2_x"]]) << 8) | int(ram[o["p2_x"] + 1])
        p1_y = (int(ram[o["p1_y"]]) << 8) | int(ram[o["p1_y"] + 1])
        p2_y = (int(ram[o["p2_y"]]) << 8) | int(ram[o["p2_y"] + 1])
        t = int(ram[o["timer"]])
        timer = None if ((t >> 4) > 9 or (t & 0xF) > 9) else (t >> 4) * 10 + (t & 0xF)
        return {
            "p1_hp": p1_hp,
            "p2_hp": p2_hp,
            "hp_max": HP_MAX,
            "p1_hp_pct": min(1.0, max(0.0, p1_hp / HP_MAX)),
            "p2_hp_pct": min(1.0, max(0.0, p2_hp / HP_MAX)),
            "p1_x": p1_x,
            "p1_y": p1_y,
            "p2_x": p2_x,
            "p2_y": p2_y,
            "camera_x": p1_x - ((int(ram[o["p1_screen_x"]]) << 8) | int(ram[o["p1_screen_x"] + 1])),
            "timer": timer,
            "dx": p2_x - p1_x,
        }

    @staticmethod
    def format_obs(o: dict) -> str:
        return (f"HP P1={o['p1_hp']:3d} P2={o['p2_hp']:3d} | X P1={o['p1_x']:3d} P2={o['p2_x']:3d} "
                f"dx={abs(o['dx']):3d} | Y {o['p1_y']}/{o['p2_y']} | 计时={o['timer']}s")

    @staticmethod
    def round_state(o: dict) -> str:
        """fighting / ko / timeover（KO 时被扣过头一方下溢成 6552x-6553x，按 >103 判 KO）。"""
        if o["p1_hp"] <= 0 or o["p1_hp"] > HP_MAX or o["p2_hp"] <= 0 or o["p2_hp"] > HP_MAX:
            return "ko"
        if o["timer"] is not None and o["timer"] <= 0:
            return "timeover"
        return "fighting"

    # ------------------------------------------------------------------ 输入
    def step(self, direction: int = 5, buttons: str = "", frames: int = 1,
             p2: tuple[int, str] | None = None) -> None:
        """走 frames 帧。

        p2=(方向, 按键) 时同一批帧里也给 2P 下键 —— 双 AI 对打接口：
            env.step(d1, b1, 1, p2=(d2, b2))
        """
        if p2 is None:
            self.env.press(direction, buttons, frames)
        else:
            self.env.wait(frames, pad_mask(direction, buttons), pad_mask(p2[0], p2[1]))

    def mask(self, direction: int, buttons: str = "") -> int:
        return pad_mask(direction, buttons)

    # ------------------------------------------------------------------ 存档
    def save(self) -> bytes:
        return self.env.save_state()

    def load(self, state: bytes) -> None:
        self.env.load_state(state)

    # ------------------------------------------------------------------ 启动进对战
    def boot_to_match(self, max_frames: int = 4000, shot: bool = False, two_players: bool = False,
                      p1_plan: dict | None = None, p2_plan: dict | None = None) -> str:
        """开机 → … → 开打，返回 'fighting' / 'timeout'。

        默认走旧版单人流程（1P 对 CPU，选人/排序等倒计时）。
        传 ``two_players=True``（或给了 p1_plan/p2_plan）时走 :class:`KOF97PreMatch`：
        1P+2P 各投币入局，两边 AI 主动选 3 人 + 主动排序；1P 单人也可用 p1_plan 让 AI 主动选人。
        """
        if two_players or p1_plan is not None or p2_plan is not None:
            pre = KOF97PreMatch(self, two_players=two_players, p1_plan=p1_plan, p2_plan=p2_plan,
                                max_frames=max(int(max_frames), 9000))
            st = pre.run()
            if st == "fighting" and shot:
                self.env.frame.save_png(self.out_dir / "00_match_start.png")
            return st
        # ---- 旧版单人流程（等倒计时，兼容旧脚本）
        self.env.wait(2700)                      # → INSERT COIN 标题
        self.env.press(5, "", 2, coin=True)      # 投币
        self.env.wait(50)
        self.env.press(5, "", 2, start=True)     # START → INFO 页
        self.env.wait(150)
        self.env.press(5, "A", 3)                # 过 INFO → SELECT TWO MODES
        self.env.wait(240)
        self.env.press(5, "A", 3)                # 选 ADVANCED → MEMBER SELECT
        self.env.wait(120)
        self.env.wait(1000)                      # 等选人倒计时走完（随机组队）
        self.env.wait(500)                       # ORDER SELECT 倒计时
        # 等真正开打：计时 BCD 秒在 0x5X 区间，且双方 HP 都是 103
        for _ in range(max_frames):
            self.env.wait(1)
            o = self.obs()
            if o["p1_hp"] == HP_MAX and o["p2_hp"] == HP_MAX and o["timer"] and 55 <= o["timer"] <= 60:
                # 再等 30 帧确认真开打（开场瞬间会闪一下）
                self.env.wait(30)
                o2 = self.obs()
                if o2["p1_hp"] == HP_MAX and o2["p2_hp"] == HP_MAX and o2["timer"] and o2["timer"] >= 55:
                    if shot:
                        self.env.frame.save_png(self.out_dir / "00_match_start.png")
                    return "fighting"
        return "timeout"


_MIRROR = {1: 3, 2: 2, 3: 1, 4: 6, 5: 5, 6: 4, 7: 9, 8: 8, 9: 7}


def mirror_dir(d: int) -> int:
    """方向左右镜像（面朝左时把 236 变成 214 之类）。"""
    return _MIRROR[d]


# ===========================================================================
# 选人界面角色表 & 队伍方案（9 列 × 3 行，索引 0..26 按行优先；1P 光标从 0 号开始，2P 从 8 号开始）
# ===========================================================================
ROSTER_EN = [
    "Kyo", "Benimaru", "Goro", "Terry", "Andy", "Joe", "Ryo", "Robert", "Yuri",
    "Leona", "Ralf", "Clark", "Athena", "Kensou", "Chin", "Chizuru", "Mai", "King",
    "Kim", "Chang", "Choi", "Yashiro", "Shermie", "Chris", "Yamazaki", "Mary", "Billy",
]
ROSTER_CN = [
    "草薙京", "二阶堂红丸", "大门五郎", "特瑞", "安迪", "东丈", "坂崎良", "罗伯特", "坂崎由莉",
    "莉安娜", "拉尔夫", "克拉克", "麻宫雅典娜", "椎拳崇", "镇元斋", "神乐千鹤", "不知火舞", "琼",
    "金家藩", "张巨汉", "蔡宝奇", "七枷社", "夏尔美", "克里斯", "山崎龙二", "布鲁·玛丽", "比利",
]
# picks: 依次选的 3 个格子（按选人顺序）；order: 出场顺序（对 picks 的下标，先出 → 次发；剩下的是第三人）
TEAMS: dict[str, dict] = {
    "japan": {"name": "日本队", "picks": [0, 1, 2], "order": [1, 0, 2]},
    "hungry_wolf": {"name": "饿狼队", "picks": [3, 4, 5], "order": [2, 0, 1]},
    "ryuko": {"name": "龙虎队", "picks": [6, 7, 8], "order": [0, 1, 2]},
    "ikari": {"name": "怒队", "picks": [9, 10, 11], "order": [0, 1, 2]},
    "psycho": {"name": "超能力队", "picks": [12, 13, 14], "order": [0, 1, 2]},
    "women": {"name": "女性队", "picks": [15, 16, 17], "order": [2, 0, 1]},
    "new_face": {"name": "新面孔队", "picks": [21, 22, 23], "order": [0, 1, 2]},
    "boss": {"name": "BOSS队", "picks": [24, 25, 26], "order": [0, 1, 2]},
}
PROFILE_TEAM = {"steady": "japan", "rush": "hungry_wolf", "keepaway": "women"}
TEAM_ORDER = ["japan", "hungry_wolf", "women", "ryuko", "ikari", "psycho", "new_face", "boss"]


def cell_name(idx: int) -> str:
    return ROSTER_CN[int(idx) % 27]


def plan_from(ref: str = "steady", taken=None, rng: random.Random | None = None) -> dict:
    """给 AI 定一套选人/排序方案。

    ref: 打法档位（steady/rush/keepaway）、内置自适应（adaptive=随机自选队伍）或队伍 id；
    taken: 已被对手占用的格子（KOF97 不能重复选人），冲突时自动顺延到下一支不重叠的队伍。
    """
    taken = set(taken or ())
    if ref in ("adaptive", "auto", "random"):
        avail = [c for c in TEAM_ORDER if not (set(TEAMS[c]["picks"]) & taken)]
        if avail:
            c = (rng or random).choice(avail)
            t = TEAMS[c]
            return {"team": c, "team_name": t["name"], "picks": list(t["picks"]),
                    "order": list(t["order"]), "source": "adaptive"}
        free = [i for i in range(27) if i not in taken]
        if len(free) >= 3:
            picks = (rng or random).sample(free, 3)
            return {"team": "custom", "team_name": "自选队", "picks": picks, "order": [0, 1, 2],
                    "source": "adaptive"}
        return {"team": "custom", "team_name": "自选队", "picks": free, "order": [0, 1, 2],
                "source": "adaptive"}
    tid = PROFILE_TEAM.get(ref, ref if ref in TEAMS else "japan")
    for c in [tid] + [t for t in TEAM_ORDER if t != tid]:
        t = TEAMS[c]
        if not (set(t["picks"]) & taken):
            return {"team": c, "team_name": t["name"], "picks": list(t["picks"]), "order": list(t["order"])}
    free = [i for i in range(27) if i not in taken][:3]
    return {"team": "custom", "team_name": "自定义队", "picks": free, "order": [0, 1, 2]}


def plan_order_names(plan: dict) -> list[str]:
    """把 plan 的 order 展开成「先锋 / 次锋 / 大将」三个中文名。"""
    picks = plan["picks"]
    a, b = plan["order"][0], plan["order"][1]
    c = [i for i in (0, 1, 2) if i not in (a, b)][0]
    return [cell_name(picks[a]), cell_name(picks[b]), cell_name(picks[c])]


# ---------------------------------------------------------------------------
# 帧级开局驱动（主动选人 + 主动排序；支持 1P 单人 / 1P+2P 双人投币入局）
# ---------------------------------------------------------------------------
class KOF97PreMatch:
    """把 KOF97 的开场菜单一步步走出来，每帧返回双方实际按下的方向和键。

    流程（2P 模式，实测 FBNeo / MVS）：
      开机 2700 帧 → 1P 投币 → 2P 投币（pad2 SELECT）→ 1P START → 2P START
      → 1P A 过 INFORMATION → 1P A 选 ADVANCED → 2P A 选 ADVANCED
      → MEMBER SELECT：两边各自移光标、按 A 选 3 名角色（内存 0x05d4/0x05d5 与 0x07d4/0x07d5 是
        1P/2P 光标行列，27 格循环；按 A 选中后光标自动前进一格；不能选对方已选的角色）
      → ORDER SELECT：两边各自移光标按 A 定「先锋」「次锋」（第三人自动大将；RAM 0xa84b/0xa85a 是已确认
        位标记，0xa850/0xa853、0xa863/0xa862 是两阶段的排序光标）
      → VS 画面 → ROUND 1 开打（双方 HP=103、计时 60）。

    每帧 step() 返回:
      {"phase": "boot/coin/start/info/select/order_wait/order/vs/done",
       "done": bool, "status": "fighting"/"timeout",
       "p1": {"d": 1..9, "b": "A".., "flag": ""/"coin"/"start", "note": 中文提示},
       "p2": {...}}
    """

    SEL_RAM = {1: (0x05d4, 0x05d5), 2: (0x07d4, 0x07d5)}
    ORD_RAM = {
        1: {"mask": 0xa84b, "cur0": 0xa850, "cur1": 0xa853, "inc": 6, "dec": 4},
        2: {"mask": 0xa85a, "cur0": 0xa863, "cur1": 0xa862, "inc": 4, "dec": 6},
    }
    ORDER_SCREEN_WAIT = 200     # 双方选满后 ORDER SELECT 过场约 180 帧
    VS_CONFIRM_FRAMES = 30      # 开打判定后再确认 30 帧

    def __init__(self, env: "KOF97FBEnv", two_players: bool = True,
                 p1_plan: dict | None = None, p2_plan: dict | None = None,
                 max_frames: int = 9000) -> None:
        self.env = env
        self.two_players = bool(two_players)
        self.p1_plan = p1_plan or plan_from("steady")
        self.p2_plan = p2_plan or plan_from("steady", taken=self.p1_plan["picks"])
        self.max_frames = int(max_frames)
        self.frames = 0
        self.phase = "boot"
        self.done = False
        self.status = "timeout"
        self._script = self._build_script()
        self._seg_i = 0
        self._seg_left = self._script[0]["n"] if self._script else 0
        self._sel = {1: self._new_sel(), 2: self._new_sel()}
        self._ord = {1: self._new_ord(), 2: self._new_ord()}
        self._order_wait_left = self.ORDER_SCREEN_WAIT
        self._confirm = 0
        self._last_info: dict | None = None
        if not self._script:
            self.phase = "select"
        else:
            self.phase = self._script[0]["phase"]

    # ------------------------------------------------------------ 脚本阶段
    @staticmethod
    def _seg(n, phase, note1, note2, p1=(5, "", ""), p2=(5, "", "")):
        return {"kind": "script", "n": int(n), "phase": phase, "note1": note1, "note2": note2,
                "p1": p1, "p2": p2}

    def _build_script(self) -> list[dict]:
        S = self._seg
        if self.two_players:
            return [
                S(2700, "boot", "AI 开机自检（约 45 秒画面，快进跳过）…", "AI 开机自检…"),
                S(2, "coin", "投币 1P：CREDIT", "准备投币", p1=(5, "", "coin")),
                S(50, "coin", "1P 已投币", "准备投币"),
                S(2, "coin", "等待 2P 投币", "投币 2P：CREDIT", p2=(5, "", "coin")),
                S(50, "coin", "等待 1P 按 START", "2P 已投币"),
                S(2, "start", "START：1P 入局", "等待 2P START", p1=(5, "", "start")),
                S(120, "start", "1P 已入局", "准备 2P START"),
                S(2, "start", "等待 2P START", "START：2P 入局", p2=(5, "", "start")),
                S(80, "info", "操作说明 INFORMATION", "2P 已入局"),
                S(3, "info", "按 A：确认 ADVANCED 模式", "等待", p1=(5, "A", "")),
                S(200, "mode", "MODE SELECT（1P）", "MODE SELECT（2P）"),
                S(3, "mode", "按 A：进入 MEMBER SELECT", "等待", p1=(5, "A", "")),
                S(100, "mode", "1P 进入选人", "按 A：确认 ADVANCED 模式", p2=(5, "A", "")),
                S(120, "select_prep", "准备选人…", "准备选人…"),
                S(12, "select_prep", "MEMBER SELECT 加载…", "MEMBER SELECT 加载…"),
            ]
        return [
            S(2700, "boot", "AI 开机自检…", "CPU 待机"),
            S(2, "coin", "投币 1P：CREDIT", "CPU 待机", p1=(5, "", "coin")),
            S(50, "coin", "1P 已投币", "CPU 待机"),
            S(2, "start", "START：1P 入局", "CPU 待机", p1=(5, "", "start")),
            S(150, "info", "操作说明 INFORMATION", "CPU 待机"),
            S(3, "info", "按 A：过 INFORMATION", "CPU 待机", p1=(5, "A", "")),
            S(240, "mode", "MODE SELECT", "CPU 待机"),
            S(3, "mode", "按 A：选 ADVANCED，进入选人", "CPU 待机", p1=(5, "A", "")),
            S(120, "select_prep", "MEMBER SELECT 加载…", "CPU 待机"),
            S(12, "select_prep", "准备选人…", "CPU 待机"),
        ]

    # ------------------------------------------------------------ 小工具
    @staticmethod
    def _new_sel() -> dict:
        return {"k": 0, "q": [], "cd": 0, "cd_after": 0, "note": "", "think": 18}

    @staticmethod
    def _new_ord() -> dict:
        return {"q": [], "cd": 0, "cd_after": 0, "tries": 0, "note": "", "think": 12}

    @staticmethod
    def _info(phase, a1, a2, note1, note2) -> dict:
        return {
            "phase": phase, "done": False, "status": "",
            "p1": {"d": a1[0], "b": a1[1], "flag": a1[2] if len(a1) > 2 else "", "note": note1},
            "p2": {"d": a2[0], "b": a2[1], "flag": a2[2] if len(a2) > 2 else "", "note": note2},
        }

    def _run_frame(self, a1, a2) -> None:
        def to_mask(a):
            return pad_mask(a[0], a[1], coin=(len(a) > 2 and a[2] == "coin"),
                            start=(len(a) > 2 and a[2] == "start"))
        self.env.env.step(to_mask(a1), to_mask(a2))
        self.frames += 1

    # ------------------------------------------------------------ 选人
    def _sel_act(self, side: int, r, plan: dict) -> tuple[int, str, str]:
        st = self._sel[side]
        picks = plan["picks"]
        names = [cell_name(i) for i in picks]
        team = plan["team_name"]
        if st["think"] > 0:
            st["think"] -= 1
            st["note"] = f"选人：{team} 观察角色表，规划队伍…"
            return 5, "", st["note"]
        if st["cd"] > 0:
            st["cd"] -= 1
            return 5, "", st["note"]
        if st["q"]:
            d, b = st["q"].pop(0)
            if not st["q"]:
                st["cd"] = st["cd_after"]
            return d, b, st["note"]
        if st["k"] >= 3:
            note = f"选人完成：{team} · 3 人已定"
            st["note"] = note
            return 5, "", note
        # 读光标（行列）
        rr, cc = self.SEL_RAM[side]
        idx = int(r[rr]) * 9 + int(r[cc])
        target = picks[st["k"]]
        if idx != target:
            delta = (target - idx) % 27
            d = 6 if delta <= 13 else 4
            st["q"] = [(d, "")] * 3
            st["cd_after"] = 10
            st["note"] = f"选人：{team} 移光标 → {names[st['k']]}"
        else:
            st["q"] = [(5, "A")] * 4
            st["cd_after"] = 20
            st["note"] = f"选人：按 A 确认 {names[st['k']]}（第 {st['k'] + 1} 位）"
            st["k"] += 1
        d, b = st["q"].pop(0)
        if not st["q"]:
            st["cd"] = st["cd_after"]
        return d, b, st["note"]

    def _step_select(self) -> dict:
        r = self.env.env.ram()
        a1 = self._sel_act(1, r, self.p1_plan)
        if self.two_players:
            a2 = self._sel_act(2, r, self.p2_plan)
        else:
            a2 = (5, "", "CPU 自动选人（1P 单人模式）")
        self._run_frame(a1, a2)
        info = self._info("select", a1, a2, a1[2], a2[2])
        done1 = self._sel[1]["k"] >= 3 and not self._sel[1]["q"] and self._sel[1]["cd"] == 0
        done2 = (not self.two_players) or (
            self._sel[2]["k"] >= 3 and not self._sel[2]["q"] and self._sel[2]["cd"] == 0)
        if done1 and done2:
            self.phase = "order_wait"
            self._order_wait_left = self.ORDER_SCREEN_WAIT
        return info

    # ------------------------------------------------------------ 排序
    def _ord_state(self, side: int, r) -> tuple[int, int]:
        """返回 (阶段 0=选先锋 1=选次锋 2=完成, 当前光标)。"""
        cfg = self.ORD_RAM[side]
        mask = int(r[cfg["mask"]])
        if (mask & 3) == 3:
            return 2, 0
        if (mask & 1) == 0:
            return 0, int(r[cfg["cur0"]])
        return 1, int(r[cfg["cur1"]])

    def _ord_act(self, side: int, r, plan: dict) -> tuple[int, str, str]:
        cfg = self.ORD_RAM[side]
        st = self._ord[side]
        stage, cur = self._ord_state(side, r)
        names = plan_order_names(plan)
        if stage == 2:
            st["q"] = []
            st["cd"] = 0
            st["note"] = f"排序完成：{' → '.join(names)}"
            return 5, "", st["note"]
        if st["think"] > 0:
            st["think"] -= 1
            st["note"] = f"排序：观察出场阵容，规划{'先锋' if stage == 0 else '次锋'}…"
            return 5, "", st["note"]
        if st["cd"] > 0:
            st["cd"] -= 1
            return 5, "", st["note"]
        if st["q"]:
            d, b = st["q"].pop(0)
            if not st["q"]:
                st["cd"] = st["cd_after"]
            return d, b, st["note"]
        label = "先锋" if stage == 0 else "次锋"
        target_slot = plan["order"][stage]
        if cur == target_slot:
            st["q"] = [(5, "A")] * 4
            st["cd_after"] = 20
            st["note"] = f"排序：按 A 定{label} → {names[stage]}"
        else:
            if stage == 0:
                delta = (target_slot - cur) % 3
                if st["tries"] >= 3:
                    d = cfg["dec"] if delta == 1 else cfg["inc"]
                else:
                    d = cfg["inc"] if delta == 1 else cfg["dec"]
            else:
                # 次锋只在剩下两人之间切换：交替试两个方向
                d = cfg["inc"] if (st["tries"] % 2 == 0) else cfg["dec"]
            st["tries"] += 1
            st["q"] = [(d, "")] * 3
            st["cd_after"] = 10
            st["note"] = f"排序：移光标选{label}（目标 {names[stage]}）"
        d, b = st["q"].pop(0)
        if not st["q"]:
            st["cd"] = st["cd_after"]
        return d, b, st["note"]

    def _step_order_wait(self) -> dict:
        a1 = a2 = (5, "", "")
        note = "双方已选满 3 人，ORDER SELECT 过场…"
        self._run_frame(a1, a2)
        self._order_wait_left -= 1
        if self._order_wait_left <= 0:
            self.phase = "order"
        return self._info("order_wait", a1, a2, note, note)

    def _step_order(self) -> dict:
        r = self.env.env.ram()
        a1 = self._ord_act(1, r, self.p1_plan)
        if self.two_players:
            a2 = self._ord_act(2, r, self.p2_plan)
        else:
            a2 = (5, "", "CPU 自动排序（1P 单人模式）")
        self._run_frame(a1, a2)
        r2 = self.env.env.ram()
        done1 = self._ord_state(1, r2)[0] == 2
        done2 = (not self.two_players) or (self._ord_state(2, r2)[0] == 2)
        info = self._info("order", a1, a2, a1[2], a2[2])
        if done1 and done2:
            self.phase = "vs"
            self._confirm = 0
        return info

    # ------------------------------------------------------------ VS → 开打
    def _step_vs(self) -> dict:
        a1 = a2 = (5, "", "")
        self._run_frame(a1, a2)
        o = self.env.obs()
        t = o["timer"]
        ok = (o["p1_hp"] == HP_MAX and o["p2_hp"] == HP_MAX and t is not None and 55 <= t <= 60)
        if ok:
            self._confirm += 1
            if self._confirm >= self.VS_CONFIRM_FRAMES:
                o2 = self.env.obs()
                if (o2["p1_hp"] == HP_MAX and o2["p2_hp"] == HP_MAX
                        and o2["timer"] is not None and o2["timer"] >= 55):
                    self.done = True
                    self.status = "fighting"
                    self.phase = "done"
                    n1 = f"开打！{self.p1_plan['team_name']}：{' → '.join(plan_order_names(self.p1_plan))}"
                    n2 = (f"开打！{self.p2_plan['team_name']}：{' → '.join(plan_order_names(self.p2_plan))}"
                          if self.two_players else "CPU 对手")
                    info = self._info("done", (5, "", ""), (5, "", ""), n1, n2)
                    info["done"] = True
                    info["status"] = self.status
                    self._last_info = info
                    return info
        else:
            self._confirm = 0
        if self.frames > self.max_frames:
            self.done = True
            self.status = "timeout"
            self.phase = "done"
        info = self._info("vs", a1, a2, "VS 画面：准备开打…", "VS 画面：准备开打…" if self.two_players else "CPU 对手")
        if self.done:
            info["done"] = True
            info["status"] = self.status
        return info

    # ------------------------------------------------------------ 对外
    def step(self) -> dict:
        """推进一帧（内部调用 env.env.step），返回该帧双方输入与提示。"""
        if self.done:
            return self._last_info
        if self._seg_i < len(self._script):
            seg = self._script[self._seg_i]
            self.phase = seg["phase"]
            a1, a2 = seg["p1"], seg["p2"]
            info = self._info(self.phase, a1, a2, seg["note1"], seg["note2"])
            self._run_frame(a1, a2)
            self._seg_left -= 1
            if self._seg_left <= 0:
                self._seg_i += 1
                if self._seg_i < len(self._script):
                    self._seg_left = self._script[self._seg_i]["n"]
                else:
                    self.phase = "select"
            if self.frames > self.max_frames and self._seg_i >= len(self._script):
                self.done = True
                self.status = "timeout"
            self._last_info = info
            return info
        if self.phase == "select":
            info = self._step_select()
        elif self.phase == "order_wait":
            info = self._step_order_wait()
        elif self.phase == "order":
            info = self._step_order()
        elif self.phase == "vs":
            info = self._step_vs()
        else:
            info = self._last_info or self._info("done", (5, "", ""), (5, "", ""), "", "")
        if self.frames > self.max_frames and not self.done:
            self.done = True
            self.status = "timeout"
            self.phase = "done"
        if self.done and info is not None:
            info["done"] = True
            info["status"] = self.status
        self._last_info = info
        return info

    def run(self, on_frame=None) -> str:
        """一路跑到开打（无头用）；返回 'fighting' / 'timeout'。"""
        while not self.done:
            info = self.step()
            if on_frame is not None:
                on_frame(info)
        return self.status

    @property
    def current_info(self) -> dict | None:
        return self._last_info


# ---------------------------------------------------------------------------
# 必杀技动作库（实测：方向为小键盘记法，6=前、4=后、2=下、3=前下、1=后下）
# 这几套指令在 Kyo / Ryo / Benimaru 这些 97 常见角色上都是通用必杀输入
# ---------------------------------------------------------------------------
MOVES: dict[str, dict] = {
    # 气功波类（Kyo 荒咬系 / Ryo 虎煌拳 / Benimaru 雷韧拳）：236 + A
    "fireball": dict(
        label="气功波 236+A",
        seq=[(2, ""), (2, ""), (3, ""), (3, ""), (6, "A"), (6, "A"), (6, "A"), (6, "A")],
        recover=22,
    ),
    # 升龙类（Kyo 鬼焼き / Ryo 虎咆 / Benimaru 空中杀法）：623 + C
    "dragon": dict(
        label="升龙 623+C",
        seq=[(6, ""), (6, ""), (2, ""), (2, ""), (3, ""), (3, ""), (3, "C"), (3, "C"), (3, "C"), (3, "C"), (3, "C")],
        recover=26,
    ),
    # 旋踢类（Kyo 胧车 / Ryo 飞燕疾风脚 / Benimaru 后旋踢）：214 + D
    "spin": dict(
        label="旋风腿 214+D",
        seq=[(2, ""), (2, ""), (1, ""), (1, ""), (4, ""), (4, ""), (4, "D"), (4, "D"), (4, "D"), (4, "D"), (4, "D")],
        recover=24,
    ),
}


# ---------------------------------------------------------------------------
# 规则 AI 的三个打法档位（擂台赛里当作三个内置选手；默认 steady 与之前完全一致）
#   fire_lo/fire_hi : 这个距离区间内放气功波 236+A
#   close / mid     : 近身 / 中距离阈值
#   close_cycle     : 近身轮换周期（t//close_cycle % 4 决定 升龙 / 轻拳 / 旋风腿）
#   mid_cycle       : 中距离每 mid_cycle 帧里隔一轮出重腿 D，否则旋风腿
#   jump_every      : 每 jump_every 帧尝试跳入（jump_max 以内）
#   dragon_air      : 对手在空中且水平距离 ≤ 该值时用升龙对空
# ---------------------------------------------------------------------------
PROFILES: dict[str, dict] = {
    "steady": dict(fire_lo=105, fire_hi=240, close=60, mid=105, close_cycle=26, mid_cycle=20,
                   jump_every=30, jump_max=200, dragon_air=85),
    "rush": dict(fire_lo=200, fire_hi=320, close=80, mid=130, close_cycle=14, mid_cycle=10,
                 jump_every=18, jump_max=300, dragon_air=95),
    "keepaway": dict(fire_lo=80, fire_hi=320, close=40, mid=80, close_cycle=30, mid_cycle=24,
                     jump_every=90, jump_max=320, dragon_air=85),
}


# ---------------------------------------------------------------------------
# 帧级规则 AI：每帧读 RAM → 选动作（普通技 + 必杀技）
# ---------------------------------------------------------------------------
class KOF97FBBot:
    """读 68K RAM 每帧做决策的 KOF97 规则 AI（无延迟，1 帧一读）。

    用法 A（批量跑）: bot.play(max_frames)  → 自动打完一回合
    用法 B（实时观看）: 每帧 bot.next_input(obs) → (方向, 按键)，再 env.step 1 帧

    招式：蹲轻拳点、重腿、跳入 + 三套必杀技（236+A 气功波 / 623+C 升龙 / 214+D 旋风腿）。
    `bot.announce` 记录最近一次放出的必杀名（UI 用），初始为 ""。
    `profile`：默认 adaptive（自适应，按战局自己换 steady/rush/keepaway 策略）；
    也兼容 steady/rush/keepaway 旧档位或自定义 dict，见 PROFILES。

    双 AI 对打接口：`bot1 = KOF97FBBot(env, side=1)`、`bot2 = KOF97FBBot(env, side=2)`，
    每帧 `env.step(d1, b1, 1, p2=(d2, b2))` —— side=2 的观测自动 1P↔2P 对调，出招方向按己方朝向镜像。
    """

    def __init__(self, env: KOF97FBEnv, side: int = 1, profile: str | dict = "adaptive") -> None:
        self.env = env
        self.side = side          # 1=给 1P 用；2=给 2P 用（观测镜像成「我方视角」）
        self.profile = dict(PROFILES["steady"])
        self.adaptive = False
        self.current_style = "steady"
        self.style_announce = ""
        self.style_announce_t = -999
        if isinstance(profile, dict):
            self.profile.update(profile)
        elif profile in ("adaptive", "auto", None):
            self.adaptive = True
        else:
            self.profile.update(PROFILES[profile])
        self.obs = env.obs()
        self.reset(self.obs)

    def _adaptive_style(self, o: dict) -> str:
        """内置 AI 自己读战局挑风格：落后→压制，领先/时间少→游斗，均势→稳健。"""
        own, opp = o["p1_hp"], o["p2_hp"]
        timer = o.get("timer", 60) or 0
        if own <= opp - 25:
            return "rush"
        if timer <= 15:
            return "keepaway" if own >= opp else "rush"
        if own >= opp + 25:
            return "keepaway"
        return "steady"

    def view(self, o: dict) -> dict:
        """把全局观测换成「我方视角」：side=2 时把 2P 字段当 p1 用。"""
        if self.side == 1:
            return o
        return {
            "p1_hp": o["p2_hp"], "p2_hp": o["p1_hp"],
            "hp_max": o["hp_max"], "p1_hp_pct": o["p2_hp_pct"], "p2_hp_pct": o["p1_hp_pct"],
            "p1_x": o["p2_x"], "p1_y": o["p2_y"], "p2_x": o["p1_x"], "p2_y": o["p1_y"],
            "camera_x": o.get("camera_x", 0), "timer": o["timer"], "dx": o["p1_x"] - o["p2_x"],
        }

    def reset(self, o: dict | None = None) -> None:
        if o is not None:
            o = self.view(o)
        self.attack_cd = 0        # 普通技收招冷却（帧）
        self.hit_flash = 0        # 挨打后拉后防的剩余帧数
        self.prev_p1_hp = o["p1_hp"] if o else None
        self.t = 0                # 决策帧计数
        self.seq: list[tuple[int, str]] = []   # 正在执行的必杀指令帧队列
        self.recover_until = -1   # 必杀出完后的硬直截止帧
        self.announce = ""        # 最近放出的必杀名（UI 显示用）
        self.announce_t = -999
        self.move_count = {"fireball": 0, "dragon": 0, "spin": 0}
        self._flip = False        # 是否面朝左（指令需镜像）
        if self.adaptive:
            self.current_style = "steady"
            self.style_announce = ""
            self.style_announce_t = -999

    def _start_move(self, name: str) -> tuple[int, str]:
        mv = MOVES[name]
        seq = mv["seq"]
        if self._flip:            # 面朝左：236→214、→→↓↓↘ 变成 ←←↓↓↙
            seq = [(mirror_dir(d), b) for d, b in seq]
        self.seq = list(seq)
        self.recover_until = self.t + len(self.seq) + mv["recover"]
        self.announce = mv["label"]
        self.announce_t = self.t
        self.move_count[name] += 1
        return self.seq.pop(0)

    # ---------------------------------------------------------------- 单帧决策
    def _decide(self, o: dict) -> tuple[int, str]:
        dx = o["p2_x"] - o["p1_x"]
        adx = abs(dx)
        self._flip = dx < 0
        toward = 6 if dx > 0 else 4
        away = 4 if dx > 0 else 6

        if self.prev_p1_hp is not None and o["p1_hp"] < self.prev_p1_hp:
            self.hit_flash = 14
        self.prev_p1_hp = o["p1_hp"]

        if self.hit_flash > 0:            # 刚挨打：先拉后防
            self.hit_flash -= 1
            return away, ""
        if o["p1_y"] < GROUND_Y:          # 自己空中
            return 5, ""
        ready = self.t > self.recover_until
        if self.adaptive:
            style = self._adaptive_style(o)
            if style != self.current_style:
                self.current_style = style
                self.style_announce = {"steady": "稳健", "rush": "压制", "keepaway": "游斗"}[style]
                self.style_announce_t = self.t
            P = PROFILES[self.current_style]
        else:
            P = self.profile
        if ready and o["p2_y"] < GROUND_Y and adx <= P["dragon_air"]:   # 对手跳过来 → 升龙对空
            self.hit_flash = 0
            return self._start_move("dragon")
        if not ready:                     # 必杀硬直中
            return 5, ""
        if self.attack_cd > 0:            # 普通技收招
            self.attack_cd -= 1
            return 5, ""
        if P["fire_lo"] <= adx <= P["fire_hi"]:   # 远距离：气功波牵制
            return self._start_move("fireball")
        if adx <= P["close"]:                     # 近身：轻拳点 + 穿插必杀
            k = (self.t // P["close_cycle"]) % 4
            if k == 1:
                return self._start_move("dragon")   # 升龙当近身对拼
            if k == 3:
                return self._start_move("spin")
            self.attack_cd = 2
            return 2, "A"
        if adx <= P["mid"]:                       # 中距离：重腿 or 旋风腿
            if (self.t // P["mid_cycle"]) % 2 == 1 and adx <= P["mid"] - 10:
                self.attack_cd = 5
                return toward, "D"
            return self._start_move("spin")
        if adx <= P["jump_max"] and self.t % P["jump_every"] == 0:   # 跳入
            self.attack_cd = 12
            return 9, "C"
        return toward, ""

    def next_input(self, o: dict) -> tuple[int, str]:
        """逐帧调用：这一帧按什么（必杀指令按帧依次吐出）。"""
        o = self.view(o)
        self.t += 1
        if self.seq:
            return self.seq.pop(0)
        return self._decide(o)

    # ---------------------------------------------------------------- 批量跑一回合
    def play(self, max_frames: int = 6000, on_frame=None) -> dict:
        """打到一方 KO 或时间耗尽；返回战报（rounds 由上层组装）。"""
        env = self.env
        o = env.obs()
        # 跳过 ROUND 开场定格（计时停在 60s、双方站着不动）
        t60 = o["timer"]
        for _ in range(600):
            env.step(5, "", 1)
            o = env.obs()
            if o["timer"] != t60:
                break
        self.reset(o)
        for f in range(max_frames):
            o = env.obs()
            rs = env.round_state(o)
            if rs != "fighting":
                return {"frames": f, "state": rs, "obs": o}
            d, b = self.next_input(o)
            env.step(d, b, 1)
            if on_frame is not None:
                on_frame(o, f)
        return {"frames": max_frames, "state": "timeout"}


def main() -> None:  # pragma: no cover - 手动调试
    with KOF97FBEnv() as env:
        t0 = time.time()
        print("boot:", env.boot_to_match(shot=True), f"{time.time()-t0:.1f}s")
        print(env.format_obs(env.obs()))