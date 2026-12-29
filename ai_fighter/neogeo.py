"""Neo Geo / 拳皇环境封装：把 RetroPad 位掩码翻译成街机摇杆 + A/B/C/D 四键。

按键映射依据 FBNeo libretro 源码（retro_input.cpp）：Neo Geo 默认使用 “Classic” 布局，
四个按键依次落在 RetroPad 的 B、A、Y、X 上，正好对应 Neo Geo CD 手柄的

        C  D
        A  B

对应 RetroPad 的

        Y  X
        B  A

角色动作空间采用格斗游戏通用的“小键盘方向 + 按键字母”记法：
    方向 1..9（5 = 回中，2 = 下，6 = 前……相对于 1P 面向右侧）
    按键 A = 轻拳，B = 轻脚，C = 重拳，D = 重脚
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import numpy as np

from .libretro_core import (
    JOYPAD_A,
    JOYPAD_B,
    JOYPAD_DOWN,
    JOYPAD_LEFT,
    JOYPAD_RIGHT,
    JOYPAD_SELECT,
    JOYPAD_START,
    JOYPAD_UP,
    JOYPAD_X,
    JOYPAD_Y,
    MEMORY_SYSTEM_RAM,
    LibretroCore,
    LibretroCoreError,
)

# --------------------------------------------------------------------------
# 按键位
# --------------------------------------------------------------------------
DIR_BITS: dict[int, int] = {
    1: (1 << JOYPAD_DOWN) | (1 << JOYPAD_LEFT),
    2: 1 << JOYPAD_DOWN,
    3: (1 << JOYPAD_DOWN) | (1 << JOYPAD_RIGHT),
    4: 1 << JOYPAD_LEFT,
    5: 0,
    6: 1 << JOYPAD_RIGHT,
    7: (1 << JOYPAD_UP) | (1 << JOYPAD_LEFT),
    8: 1 << JOYPAD_UP,
    9: (1 << JOYPAD_UP) | (1 << JOYPAD_RIGHT),
}

# Neo Geo 四键 → RetroPad（FBNeo Classic 布局）
BUTTON_BITS: dict[str, int] = {
    "A": 1 << JOYPAD_B,  # 轻拳
    "B": 1 << JOYPAD_A,  # 轻脚
    "C": 1 << JOYPAD_Y,  # 重拳
    "D": 1 << JOYPAD_X,  # 重脚
}
START_BIT = 1 << JOYPAD_START
COIN_BIT = 1 << JOYPAD_SELECT

# 组合动作空间（给强化学习 / 搜索用）：9 个方向 × 16 种按键组合 = 144
N_DIRECTIONS = 9
N_BUTTON_COMBOS = 16
N_ACTIONS = N_DIRECTIONS * N_BUTTON_COMBOS  # 144
_BUTTON_ORDER = ("A", "B", "C", "D")


def pad_mask(direction: int = 5, buttons: str | int = "", start: bool = False, coin: bool = False) -> int:
    """把 (方向, 按键) 变成 RetroPad 位掩码。

    buttons 可以是字符串（如 "A"、"BD"）或 0..15 的按键组合编号。
    """
    if direction not in DIR_BITS:
        raise ValueError(f"方向必须是 1..9（小键盘记法），收到 {direction}")
    mask = DIR_BITS[direction]
    if isinstance(buttons, int):
        if not 0 <= buttons < 16:
            raise ValueError("按键组合编号必须在 0..15")
        for i, ch in enumerate(_BUTTON_ORDER):
            if buttons & (1 << i):
                mask |= BUTTON_BITS[ch]
    else:
        for ch in str(buttons).upper():
            if ch not in BUTTON_BITS:
                raise ValueError(f"未知按键 {ch!r}，只支持 A/B/C/D")
            mask |= BUTTON_BITS[ch]
    if start:
        mask |= START_BIT
    if coin:
        mask |= COIN_BIT
    return mask


def action_id(direction: int, buttons: str | int = "") -> int:
    """返回 0..143 的离散动作编号（direction 1..9 → 0..8）。"""
    if isinstance(buttons, str):
        b = 0
        for ch in buttons.upper():
            b |= 1 << _BUTTON_ORDER.index(ch)
    else:
        b = int(buttons)
    return (direction - 1) * N_BUTTON_COMBOS + b


def decode_action(action: int) -> tuple[int, str]:
    """144 个动作编号 → (方向, 按键字符串)。"""
    if not 0 <= action < N_ACTIONS:
        raise ValueError(f"动作编号必须在 0..{N_ACTIONS - 1}")
    direction = action // N_BUTTON_COMBOS + 1
    combo = action % N_BUTTON_COMBOS
    buttons = "".join(ch for i, ch in enumerate(_BUTTON_ORDER) if combo & (1 << i))
    return direction, buttons


_SEG_RE = re.compile(r"^\s*(\d+)\s*x\s*([1-9])\s*([ABCDabcdscSC]*)\s*$")


def parse_script(script: str) -> list[tuple[int, int, int]]:
    """解析简单操作脚本（帧数x方向[按键]），例如 "120x5,10x2,40x2A,8x5s"。

    末尾可跟 s（START）或 c（COIN）。返回 [(frames, p1_mask, p2_mask)]，这里只填 p1_mask。
    """
    out: list[tuple[int, int, int]] = []
    if not script.strip():
        return out
    for seg in script.split(","):
        m = _SEG_RE.match(seg)
        if not m:
            raise ValueError(f"无法解析脚本片段: {seg!r}（格式如 40x2A）")
        frames = int(m.group(1))
        direction = int(m.group(2))
        flags = m.group(3)
        buttons = "".join(c for c in flags if c.upper() in BUTTON_BITS)
        mask = pad_mask(direction, buttons, start="s" in flags.lower(), coin="c" in flags.lower())
        out.append((frames, mask, 0))
    return out


# 常见拳皇 ROM 的显示名与 FBNeo romset 名（文件需自行准备，本项目不附带）
KNOWN_GAMES: dict[str, dict[str, str]] = {
    "kof98": {"rom": "kof98.zip", "title": "THE KING OF FIGHTERS '98 - THE SLUGFEST"},
    "kof97": {"rom": "kof97.zip", "title": "THE KING OF FIGHTERS '97"},
}


class NeoGeoEnv:
    """FBNeo 内核上的 Neo Geo 环境：逐帧步进、注入输入、读画面、读 68K 工作 RAM。

    典型用法::

        with NeoGeoEnv("roms/kof98.zip") as env:
            env.wait(300)                       # 开机 300 帧
            env.press(5, "s", 6)                # 按 START
            env.press(2, "A", 8)                # 蹲下轻拳
            env.frame.save_png("out/shot.png")  # 保存当前画面
            ram = env.ram()                     # 64KB 工作 RAM 的副本
    """

    def __init__(
        self,
        rom_path: str | os.PathLike,
        system_dir: str | os.PathLike | None = None,
        save_dir: str | os.PathLike | None = None,
        core_path: str | os.PathLike | None = None,
        options: dict[str, str] | None = None,
        headless_log: bool = False,
    ):
        root = Path(__file__).resolve().parent.parent
        self.rom_path = Path(rom_path)
        if core_path is None:
            core_path = root / "vendor" / "fbneo" / "fbneo_libretro.dll"
        if system_dir is None:
            system_dir = root / "roms"  # neogeo.zip（BIOS）放这里
        if save_dir is None:
            save_dir = root / "saves"
        Path(save_dir).mkdir(parents=True, exist_ok=True)
        Path(system_dir).mkdir(parents=True, exist_ok=True)
        self._core = LibretroCore(
            core_path,
            system_dir=system_dir,
            save_dir=save_dir,
            options=options,
            log=(lambda s: print(s, file=sys.stderr)) if headless_log else None,
        )
        try:
            self._core.load(self.rom_path)
        except Exception:
            self._core.close()
            raise
        self.ram_size = self._core.memory(MEMORY_SYSTEM_RAM)[1]

    # -------------------------------------------------------------- 基本信息
    @property
    def core(self) -> LibretroCore:
        return self._core

    @property
    def frame(self):
        """最近一帧原始画面（Frame 对象）。"""
        return self._core.frame

    def screen_rgb(self):
        """最近一帧的 RGB 数组 (H, W, 3) uint8。"""
        if self._core.frame is None:
            raise LibretroCoreError("还没有任何画面帧")
        return self._core.frame.to_rgb()

    # ---------------------------------------------------------------- 驱动
    def wait(self, frames: int, p1: int = 0, p2: int = 0) -> None:
        """两个玩家都保持固定掩码跑若干帧。"""
        self._core.set_pads(p1, p2)
        for _ in range(frames):
            self._core.run_frame()

    def press(self, direction: int = 5, buttons: str = "", frames: int = 1,
              start: bool = False, coin: bool = False, p2: int = 0) -> None:
        """1P 保持某个动作若干帧（p2 是 2P 的原始掩码）。"""
        self.wait(frames, pad_mask(direction, buttons, start=start, coin=coin), p2)

    def play_script(self, script: str, p2: int = 0) -> None:
        """按 parse_script 的格式执行一段操作脚本。"""
        for frames, mask, _ in parse_script(script):
            self.wait(frames, mask, p2)

    def step(self, p1_mask: int, p2_mask: int = 0) -> None:
        self._core.set_pads(p1_mask, p2_mask)
        self._core.run_frame()

    def reset(self) -> None:
        self._core.reset()

    # ---------------------------------------------------------------- 存档
    def save_state(self) -> bytes:
        return self._core.save_state()

    def load_state(self, state: bytes) -> None:
        self._core.load_state(state)

    def save_state_file(self, path: str | os.PathLike) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(self.save_state())

    def load_state_file(self, path: str | os.PathLike) -> None:
        self.load_state(Path(path).read_bytes())

    # ---------------------------------------------------------------- 内存
    def ram(self) -> np.ndarray:
        """Neo Geo 68K 工作 RAM 的副本（uint8 一维数组，通常 64KB）。

        偏移 0 对应 68K 地址 0x100000（游戏自己的变量地址减 0x100000 即为偏移）。
        """
        raw = self._core.read_memory(MEMORY_SYSTEM_RAM)
        return np.frombuffer(raw, dtype=np.uint8).copy()

    def ram_u16(self, offset: int) -> int:
        """按小端读 16 位（68K 是大端，注意换算；多数血量/坐标单字节即可）。"""
        return int.from_bytes(self._core.read_memory_at(offset, 2), "little")

    def peek8(self, addr68k: int) -> int:
        """按 68K 地址读 1 字节，例如 0x108239。"""
        return self._core.read_memory_at(addr68k - 0x100000, 1)[0]

    def close(self) -> None:
        self._core.close()

    def __enter__(self) -> "NeoGeoEnv":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------- 常用 ROM 解析
    @classmethod
    def for_game(cls, game: str, roms_dir: str | os.PathLike | None = None, **kwargs) -> "NeoGeoEnv":
        """按游戏短名（kof98 / kof97 或任意 FBNeo romset 名）打开 roms/<name>.zip。"""
        root = Path(__file__).resolve().parent.parent
        roms = Path(roms_dir) if roms_dir else root / "roms"
        meta = KNOWN_GAMES.get(game.lower())
        rom_name = meta["rom"] if meta else f"{game.lower()}.zip"
        rom_path = roms / rom_name
        if not rom_path.is_file():
            raise FileNotFoundError(
                f"找不到 ROM：{rom_path}\n"
                f"请把你自己合法持有的 ROM 放到 {rom_dir_hint(roms)}，"
                f"并把 Neo Geo BIOS（neogeo.zip）放在同一目录。"
            )
        return cls(rom_path, system_dir=roms, **kwargs)


def rom_dir_hint(roms: Path) -> str:
    return str(roms)