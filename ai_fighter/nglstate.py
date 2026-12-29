"""NGLSTATE 存档（NeoGeoLauncher F5）解析：把 .state 还原成 68K 工作 RAM。

文件格式（实测 kof97 @ NeoGeoLauncher 0.16，`states/a074c03d/slot1.state`）:
    offset 0   : b"NGLSTATE"
    offset 8   : u32 version (=1)
    offset 12  : u32 game hash（kof97 = 0xa074c03d，就是 states/<hash>/ 目录名）
    offset 16  : u32 校验/种子（kof97 = 0x6b324abc）
    offset 20  : u32 0
    offset 24  : u32 采样号（0x57b6）
    offset 28  : u32 0
    offset 32  : u64 解压后快照长度（kof97 = 8,992,766）
    offset 40  : u64 压缩数据长度（= 文件长度 - 48 = 446,504）
    offset 48  : zlib 流（头 `78 01`）→ 约 9MB 的模拟器全量状态快照

解压后的快照按 68K 地址排布：**offset 0x100000 起 64KB 就是 68K 工作 RAM**
（AES 卡带 0x100000-0x10FFFF；2MB 镜像的其余部分全 0）。实测确认的 KOF97 字段
（全部通过 F5 快照 + 截图对照验证）：

    | 68K 地址 | 含义 | 验证方式 |
    |---|---|---|
    | 0x1082AA | P1 HP（0..103，满血 103） | 截图血条 80% ↔ 82/103；受击递减 |
    | 0x1084AA | P2 HP | P2 掉血 100%→96% ↔ 103→99 |
    | 0x10818A | P1 世界 X（像素） | 走到舞台左边界=32；世界 X−屏幕 X=镜头 X |
    | 0x108196 | P1 屏幕 X（镜头内） | 左走撞边停在 32；与截图角色位置一致 |
    | 0x108198 | P1 Y（地面 216，跳起变小） | 按 UP：216→176→138→151→216 |
    | 0x10838A | P2 世界 X | 与 P1 同构，截图位置吻合（L0=382、L10=182） |
    | 0x108396 | P2 屏幕 X | 同上（158→182） |
    | 0x108398 | P2 Y | 同上 |
    | 0x10A8AC | 高字节：回合倒计时 BCD（0x60=60 秒）；低字节：秒内帧计数 | 截图 59/58/57/55 ↔ 0x60/0x59/0x57/0x55 |
    | 0x10A8AD | 秒内帧计数（十六进制 0..59） | 逐秒循环 |

镜头 X = 世界 X − 屏幕 X（P1/P2 的同一时刻差值相等）。
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

MAGIC = b"NGLSTATE"
HEADER_SIZE = 48
_HEADER = struct.Struct("<8sIIIIIIQQ")  # magic, version, game_hash, f16, f20, f24, f28, usize, csize

# 解压后快照里 68K 工作 RAM 的起点：快照 offset 0x100000 == 68K 地址 0x100000
RAM_BASE_ADDR = 0x100000
RAM_BASE_OFF = 0x100000
RAM_SIZE = 0x10000  # AES 卡带工作 RAM 64KB

KOF97_GAME_HASH = 0xA074C03D

# KOF97 实测字段（68K 地址）
KOF97_FIELDS = {
    "p1_hp": 0x1082AA,
    "p2_hp": 0x1084AA,
    "p1_x": 0x10818A,        # 世界 X
    "p1_screen_x": 0x108196,  # 镜头内屏幕 X
    "p1_y": 0x108198,
    "p2_x": 0x10838A,
    "p2_screen_x": 0x108396,
    "p2_y": 0x108398,
    "timer": 0x10A8AC,       # 高字节 BCD 秒，低字节秒内帧
}
KOF97_HP_MAX = 103
KOF97_GROUND_Y = 216


def _bcd(v: int) -> int | None:
    """BCD 字节 → 十进制；非法 BCD 返回 None。"""
    hi, lo = (v >> 4) & 0xF, v & 0xF
    if hi > 9 or lo > 9:
        return None
    return hi * 10 + lo


class NGLState:
    """一份已解压的 NGLSTATE 快照：可读 68K 工作 RAM 字段。"""

    def __init__(self, blob: bytes, header: dict | None = None) -> None:
        self.blob = blob
        self.header = header or {}
        self.ram = blob[RAM_BASE_OFF:RAM_BASE_OFF + RAM_SIZE]

    # ---------- 解析文件 ----------
    @classmethod
    def from_bytes(cls, data: bytes) -> "NGLState":
        if len(data) < HEADER_SIZE or data[:8] != MAGIC:
            raise ValueError("不是 NGLSTATE 存档（magic 不符）")
        magic, version, game_hash, f16, f20, f24, f28, usize, csize = _HEADER.unpack_from(data, 0)
        payload = data[HEADER_SIZE:HEADER_SIZE + csize] if csize else data[HEADER_SIZE:]
        blob = zlib.decompress(payload)
        if usize and len(blob) != usize:
            raise ValueError(f"解压长度不符: {len(blob)} != {usize}")
        header = {
            "version": version,
            "game_hash": game_hash,
            "field16": f16,
            "field24": f24,
            "uncompressed_size": usize,
            "compressed_size": csize,
        }
        return cls(blob, header)

    @classmethod
    def from_file(cls, path: str | Path) -> "NGLState":
        return cls.from_bytes(Path(path).read_bytes())

    # ---------- 读 RAM（68K 地址入参） ----------
    def u8(self, addr: int) -> int:
        return self.ram[addr - RAM_BASE_ADDR]

    def u16(self, addr: int) -> int:
        return struct.unpack_from(">H", self.ram, addr - RAM_BASE_ADDR)[0]

    def s16(self, addr: int) -> int:
        return struct.unpack_from(">h", self.ram, addr - RAM_BASE_ADDR)[0]

    # ---------- KOF97 业务字段 ----------
    def kof97(self) -> dict:
        """读出 KOF97 当前帧的 RAM 观测：血量/坐标/镜头/计时。"""
        f = KOF97_FIELDS
        p1_hp = self.u16(f["p1_hp"])
        p2_hp = self.u16(f["p2_hp"])
        v = self.u16(f["timer"])
        timer = _bcd((v >> 8) & 0xFF)
        frame_in_sec = v & 0xFF
        return {
            "p1_hp": p1_hp,
            "p2_hp": p2_hp,
            "hp_max": KOF97_HP_MAX,
            "p1_hp_pct": min(1.0, p1_hp / KOF97_HP_MAX),
            "p2_hp_pct": min(1.0, p2_hp / KOF97_HP_MAX),
            "p1_x": self.u16(f["p1_x"]),
            "p1_y": self.u16(f["p1_y"]),
            "p2_x": self.u16(f["p2_x"]),
            "p2_y": self.u16(f["p2_y"]),
            "p1_screen_x": self.u16(f["p1_screen_x"]),
            "p2_screen_x": self.u16(f["p2_screen_x"]),
            "camera_x": self.u16(f["p1_x"]) - self.u16(f["p1_screen_x"]),
            "timer": timer,
            "frame_in_sec": frame_in_sec,
        }


def format_obs(obs: dict) -> str:
    """把 kof97() 的结果排成一行可读文本。"""
    return (
        f"HP P1={obs['p1_hp']:3d}({obs['p1_hp_pct']*100:3.0f}%) P2={obs['p2_hp']:3d}({obs['p2_hp_pct']*100:3.0f}%)"
        f" | X P1={obs['p1_x']:3d} P2={obs['p2_x']:3d} dx={abs(obs['p2_x']-obs['p1_x']):3d}"
        f" | 屏幕X P1={obs['p1_screen_x']:3d} P2={obs['p2_screen_x']:3d} 镜头={obs['camera_x']:3d}"
        f" | Y P1={obs['p1_y']:3d} P2={obs['p2_y']:3d}"
        f" | 计时={obs['timer']}s+{obs['frame_in_sec']}f"
    )