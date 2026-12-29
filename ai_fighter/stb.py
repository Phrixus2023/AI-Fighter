"""Super Tilt Bro (NES, WTFPL) 环境封装 —— 白盒读 RAM + 帧级输入 + 即时存档。

游戏来源：https://super-tilt-bro.com/ （开源 NES 平台格斗游戏，许可 WTFPL）
ROM：roms/stb/stb_igbik.nes（官网 /shares/ 公开分享的 2.beta9 改版）
内核：vendor/nes/fceumm_libretro.dll（无头 libretro 前端 ai_fighter.libretro_core）

用法::

    from ai_fighter.stb import STBEnv
    env = STBEnv()
    env.boot()                      # 自动过标题/菜单，停在对战开局
    frame, info = env.step("RIGHT")
    env.save_match_state()          # 之后 reset() 可瞬间回到开局
    env.close()
"""
from __future__ import annotations

import os
from pathlib import Path

from .libretro_core import (
    JOYPAD_A, JOYPAD_B, JOYPAD_DOWN, JOYPAD_LEFT, JOYPAD_RIGHT,
    JOYPAD_SELECT, JOYPAD_START, JOYPAD_UP, MEMORY_SYSTEM_RAM,
    Frame, LibretroCore,
)

ROOT = Path(__file__).resolve().parent.parent
STB_ROM = ROOT / "roms" / "stb" / "stb_igbik.nes"
FCEUMM = ROOT / "vendor" / "nes" / "fceumm_libretro.dll"
NES_SYSTEM_DIR = ROOT / "roms" / "stb"

# NES / RetroPad 按键位（与 libretro_core.JOYPAD_* 一致）
NES_BITS = {
    "A": 1 << JOYPAD_A,
    "B": 1 << JOYPAD_B,
    "SELECT": 1 << JOYPAD_SELECT,
    "START": 1 << JOYPAD_START,
    "UP": 1 << JOYPAD_UP,
    "DOWN": 1 << JOYPAD_DOWN,
    "LEFT": 1 << JOYPAD_LEFT,
    "RIGHT": 1 << JOYPAD_RIGHT,
}

# NES 主 RAM（2KB）中已实测验证的字段（FCEUmm / Nestopia 通用，偏移即 SYSTEM_RAM 偏移）
# 验证方式：反复攻击对手后该字节随 HUD 显示的百分比递增（每击 +2）
#   0x2C = P1 伤害百分比（镜像 0x6A）    0x2D = P2 伤害百分比（镜像 0x6B）
STB_MEM = {
    "p1_damage": 0x2C,
    "p2_damage": 0x2D,
    "p1_damage_mirror": 0x6A,
    "p2_damage_mirror": 0x6B,
    # 位置（2026-12-28 实测，FCEUmm）：驱动 P1 左/右 30 帧，x 从 64 → 10 / 121；
    # 驱动 P2 左/右 30 帧，x 从 160 → 115 / 204；跳跃时 y 128 → 114
    "p1_x": 0x05A0,
    "p1_y": 0x05A2,
    "p2_x": 0x05AD,
    "p2_y": 0x05AF,
}

# 已验证：P1 在 P2 左侧朝右走约 44 帧后原地按 A 可命中 P2（每击 2%）；P2 左移约 52 帧后按 A 可命中 P1
OPENING_P1_SCRIPT = "44:RIGHT,5:ATTACK,25:NOOP"


# 游戏内键位（README 手柄图）：
#   方向键 = 移动 / 上 = 跳 / 下 = 护盾
#   A = 攻击（配合方向出不同招）
#   B = 特殊技（配合方向出不同招）
#   START = 暂停/确认  SELECT = 未用
#
# 动作空间：12 个常用操作（名称 → 需要按住的按键元组）
STB_ACTIONS: list[tuple[str, tuple[str, ...]]] = [
    ("NOOP", ()),
    ("LEFT", ("LEFT",)),
    ("RIGHT", ("RIGHT",)),
    ("JUMP", ("UP",)),
    ("SHIELD", ("DOWN",)),
    ("ATTACK", ("A",)),
    ("SPECIAL", ("B",)),
    ("LEFT_ATTACK", ("LEFT", "A")),
    ("RIGHT_ATTACK", ("RIGHT", "A")),
    ("LEFT_SPECIAL", ("LEFT", "B")),
    ("RIGHT_SPECIAL", ("RIGHT", "B")),
    ("JUMP_ATTACK", ("UP", "A")),
    ("JUMP_SPECIAL", ("UP", "B")),
    ("JUMP_LEFT", ("UP", "LEFT")),
    ("JUMP_RIGHT", ("UP", "RIGHT")),
    ("PAUSE", ("START",)),
]
ACTION_ID = {name: i for i, (name, _) in enumerate(STB_ACTIONS)}


def encode_action(action: int | str) -> int:
    """动作编号/名称 → NES 按键位掩码。"""
    if isinstance(action, str):
        action = ACTION_ID[action]
    if not 0 <= action < len(STB_ACTIONS):
        raise ValueError(f"动作编号超出范围 0..{len(STB_ACTIONS) - 1}: {action}")
    mask = 0
    for btn in STB_ACTIONS[action][1]:
        mask |= NES_BITS[btn]
    return mask


def decode_action(mask: int) -> list[str]:
    """按键位掩码 → 可能的动作名称列表（用于调试）。"""
    hits = []
    for name, btns in STB_ACTIONS:
        m = 0
        for b in btns:
            m |= NES_BITS[b]
        if m == mask:
            hits.append(name)
    return hits or [f"raw:{mask:#06x}"]


class STBEnv:
    """Super Tilt Bro 单环境：两个手柄端口（P1/P2）都可由外部脚本驱动。"""

    def __init__(
        self,
        rom_path: str | os.PathLike = STB_ROM,
        core_path: str | os.PathLike = FCEUMM,
        options: dict[str, str] | None = None,
    ) -> None:
        self.rom_path = Path(rom_path)
        self.core_path = Path(core_path)
        if not self.rom_path.exists():
            raise FileNotFoundError(f"缺少 ROM：{self.rom_path}")
        if not self.core_path.exists():
            raise FileNotFoundError(f"缺少 NES 内核：{self.core_path}")
        self.core = LibretroCore(
            self.core_path,
            system_dir=NES_SYSTEM_DIR,
            save_dir=ROOT / "saves",
            options=options or {},
        )
        self.core.load(self.rom_path)
        self.frames_in_match = 0
        self.match_state: bytes | None = None
        self.p1_action: int | str = 0
        self.p2_action: int | str = 0
        self.last_frame: Frame | None = None

    # ---------- 生命周期 ----------
    def close(self) -> None:
        self.core.close()

    def __enter__(self) -> "STBEnv":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------- 菜单引导 ----------
    def _hold(self, p1_mask: int, p2_mask: int, frames: int) -> Frame:
        self.core.set_pads(p1_mask, p2_mask)
        f = None
        for _ in range(frames):
            f = self.core.run_frame()
        assert f is not None
        return f

    def _tap(self, btn: str, frames: int = 4, settle: int = 50, port: int = 1) -> Frame:
        m = NES_BITS[btn]
        self.core.set_pads(m if port == 1 else 0, m if port == 2 else 0)
        for _ in range(frames):
            self.core.run_frame()
        self.core.set_pads(0, 0)
        f = None
        for _ in range(settle):
            f = self.core.run_frame()
        assert f is not None
        return f

    def boot(self, settle: int = 60) -> Frame:
        """从开机自动走完 标题→GAME MODE(LOCAL)→OPTIONS→选人→选场地→对战开局。

        菜单流程（实测 2.beta9）：
          1. 标题画面任意键
          2. GAME MODE：默认光标在 LOCAL → START
          3. OPTIONS（音乐/命数/P2 难度）→ START
          4. VS 选人：P1 按 A 锁定 → P2 按 A 锁定
          5. 选场地（默认 FLATLAND）→ START
          6. 进入对战画面（双方 000%，顶部平台）
        """
        self.core.reset()
        self._hold(0, 0, 300)               # 标题画面
        self._tap("START", 4, 55)            # → GAME MODE
        self._tap("START", 4, 55)            # → OPTIONS
        self._tap("START", 4, 90)            # → VS 选人
        self._tap("A", 4, 60, port=1)        # P1 锁定角色
        self._tap("A", 4, 60, port=2)        # P2 锁定角色
        f = self._tap("START", 4, settle)    # 选场地确认 → 进入对战
        f = self._hold(0, 0, 30)
        self.match_state = self.core.save_state()
        self.frames_in_match = 0
        self.last_frame = f
        return f

    # ---------- 对局接口 ----------
    def reset(self, use_match_state: bool = True) -> Frame:
        """重置到对战开局（如果已 boot，则读即时存档瞬间回到开局）。"""
        if use_match_state and self.match_state is not None:
            self.core.load_state(self.match_state)
        else:
            return self.boot()
        self.frames_in_match = 0
        self.p1_action = self.p2_action = 0
        self.core.set_pads(0, 0)
        self.last_frame = self.core.run_frame()
        assert self.last_frame is not None
        return self.last_frame

    def step(
        self,
        p1_action: int | str,
        p2_action: int | str = "NOOP",
        frames: int = 1,
    ) -> tuple[Frame, dict]:
        """按住给定动作 frames 帧。返回 (最后一帧画面, info)。"""
        m1 = encode_action(p1_action)
        m2 = encode_action(p2_action)
        self.p1_action, self.p2_action = p1_action, p2_action
        self.core.set_pads(m1, m2)
        f = None
        for _ in range(frames):
            f = self.core.run_frame()
            self.frames_in_match += 1
        assert f is not None
        self.last_frame = f
        return f, self.info()

    def step_raw(self, p1_mask: int, p2_mask: int = 0, frames: int = 1) -> tuple[Frame, dict]:
        """直接给 NES 按键掩码（用于组合键/自定义测试）。"""
        self.core.set_pads(p1_mask, p2_mask)
        f = None
        for _ in range(frames):
            f = self.core.run_frame()
            self.frames_in_match += 1
        assert f is not None
        self.last_frame = f
        return f, self.info()

    def damage(self) -> dict:
        """读取双方伤害百分比（0 起，越大越危险）。白盒直接读 RAM，无需看画面。"""
        ram = self.read_ram()
        return {
            "p1": ram[STB_MEM["p1_damage"]],
            "p2": ram[STB_MEM["p2_damage"]],
            "p1_mirror": ram[STB_MEM["p1_damage_mirror"]],
            "p2_mirror": ram[STB_MEM["p2_damage_mirror"]],
        }

    def position(self) -> dict:
        """读取双方位置（白盒 RAM）：p1_x / p1_y / p2_x / p2_y（屏幕像素，y 越大越低）。"""
        ram = self.read_ram()
        return {
            "p1_x": ram[STB_MEM["p1_x"]],
            "p1_y": ram[STB_MEM["p1_y"]],
            "p2_x": ram[STB_MEM["p2_x"]],
            "p2_y": ram[STB_MEM["p2_y"]],
        }

    def run_script(self, script: str, p2_script: str | None = None) -> Frame:
        """执行文本脚本，格式 ``"44:RIGHT,5:ATTACK,25:NOOP"``（帧数:动作名）。

        p2_script 为 None 时 P2 一直 NOOP；否则按同样格式驱动 P2。
        """
        def parse(s: str) -> list[tuple[int, str]]:
            out = []
            for seg in s.replace(" ", "").split(","):
                if not seg:
                    continue
                n, name = seg.split(":", 1)
                if name not in ACTION_ID:
                    raise ValueError(f"未知动作 {name}，可选：{', '.join(ACTION_ID)}")
                out.append((int(n), name))
            return out

        steps = [(n, a, "NOOP") for n, a in parse(script)]
        if p2_script is not None:
            # P2 脚本按自身时间轴展开；与 P1 的步长不一定对齐，逐帧合成
            steps2 = parse(p2_script)
            total = max(sum(n for n, _ in parse(script)), sum(n for n, _ in steps2))
            m1 = []
            for n, a in parse(script):
                m1 += [encode_action(a)] * n
            m2 = []
            for n, a in parse(p2_script):
                m2 += [encode_action(a)] * n
            m1 += [0] * (total - len(m1))
            m2 += [0] * (total - len(m2))
            self.core.set_pads(0, 0)
            f = None
            for a, b in zip(m1, m2):
                f, _ = self.step_raw(a, b, 1)
            assert f is not None
            return f
        f = None
        for n, a, _ in steps:
            f, _ = self.step(a, "NOOP", n)
        assert f is not None
        return f

    def info(self) -> dict:
        return {
            "frames_in_match": self.frames_in_match,
            "p1_action": self.p1_action,
            "p2_action": self.p2_action,
            "ram": self.read_ram(),
            "damage": self.damage(),
        }

    # ---------- 白盒读取 ----------
    def read_ram(self) -> bytes:
        """NES 主 RAM 2KB（CPU $0000-$07FF 镜像）。"""
        return self.core.read_memory(MEMORY_SYSTEM_RAM)

    def read_ram_at(self, offset: int, length: int = 1) -> bytes:
        return self.core.read_memory_at(offset, length, MEMORY_SYSTEM_RAM)

    def state(self) -> bytes:
        return self.core.save_state()

    def load_state(self, state: bytes) -> None:
        self.core.load_state(state)

    def screenshot(self, path: str | os.PathLike) -> None:
        assert self.last_frame is not None, "还没有画面：先 boot()/step()"
        self.last_frame.save_png(path)

class STBBot:
    """白盒规则 AI：读 RAM 坐标 + 伤害 → 自己决定走位和出招，AI 打完整局。

    实测结论（FCEUmm）：
      - 走近后第一下 A 必“推”对手 2px 但不算伤害（挥空），第二下起才扣血（每下 +2%）
      - A 必须松手再按：一直按住只会出一下；节奏“按住 5 帧 + 松 22 帧”可连续奏效
      - 连打几轮后会把对手击飞（P2 x: 162 → 185，+5%），此时距离 > 30，要重新走近再打
    策略：距离 > ATTACK_REACH 就朝对手走；否则打一轮“5 帧 A + 22 帧松手”，打完重新看位置。
    """

    ATTACK_REACH = 16   # |dx| ≤ 16 就出拳；太远先走位（实战：走近后 dist≈9 命中）
    ATTACK_HOLD = 5
    ATTACK_REST = 22
    WALK_TICK = 4

    def __init__(self, env: STBEnv) -> None:
        self.env = env

    def decide(self) -> tuple[str, int, str]:
        """读取当前位置 → 返回 (按键动作, 帧数, 类型 walk|attack)。"""
        pos = self.env.position()
        dx = pos["p2_x"] - pos["p1_x"]
        if abs(dx) > self.ATTACK_REACH:
            return ("RIGHT" if dx > 0 else "LEFT"), self.WALK_TICK, "walk"
        return "ATTACK", self.ATTACK_HOLD, "attack"

    def play(self, total_frames: int, report_every: int = 60,
             p2_action: str = "NOOP", stop_after_ko: bool = True) -> list[dict]:
        """让 AI 自己打 total_frames 帧；返回逐秒状态日志。

        stop_after_ko=True：一旦把对手打出界（伤害从 ≥2% 归零 = 掉一条命，重新落回顶层平台），
        视为 KO 完成立即返回；不去处理“对手复活后在平台上方”的后续局面。
        """
        log: list[dict] = []
        done = 0
        next_report = 0
        last_p2d = 0
        while done < total_frames:
            action, n, mode = self.decide()
            n = min(n, total_frames - done)
            self.env.step(action, p2_action, n)
            done += n
            if mode == "attack" and done < total_frames:
                rest = min(self.ATTACK_REST, total_frames - done)
                self.env.step("NOOP", p2_action, rest)
                done += rest
            cur_p2d = self.env.damage()["p2"]
            ko = stop_after_ko and last_p2d >= 2 and cur_p2d == 0
            if done >= next_report or ko:
                d = self.env.damage()
                pos = self.env.position()
                entry = {"frame": done, "action": action, **pos,
                         "p1_damage": d["p1"], "p2_damage": d["p2"], "ko": ko}
                log.append(entry)
                print("  [STBBot] f=%4d p1_x=%3d p2_x=%3d  P1=%3d%%  P2=%3d%%  act=%s%s"
                      % (done, entry["p1_x"], entry["p2_x"],
                         entry["p1_damage"], entry["p2_damage"], action,
                         "  << 击飞 KO!" if ko else ""))
                next_report = done + report_every
            last_p2d = cur_p2d
            if ko:
                break
        return log
