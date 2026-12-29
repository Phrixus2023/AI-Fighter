"""拳皇 97/98 内存地址候选表（需用 RAM 探针实测确认后，把 “verified” 改为 True）。

地址是 68K 总线地址；FBNeo libretro 的 SYSTEM_RAM 直接暴露 Neo Geo 的 “68K RAM” 块，
CPU 地址 0x100000 对应数组偏移 0，所以：offset = addr - 0x100000。

来源说明：
* 0x108239 / 0x108439 来自中文金手指资料里 KOF98 “1P / 2P 生命值为零” 的作弊码地址
  （http://www.hackrom.cn/html/3/620.html），与 Neo Geo 工作 RAM 落在 0x100000 起的布局吻合，
  但 FBNeo 的 romset、AES/MVS 模式都可能有差异，必须实测。

如何实测（有 ROM 后）：
    .venv\\Scripts\\python.exe scripts\\ram_probe.py kof98 --state-in out\\fight.state \
        --watch 0x108239,0x108439 --watch-frames 600
进练习模式/对战让 CPU 打你一下，观察哪个地址从 0x67 之类的值往下掉，即为生命值。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MemAddress:
    name: str
    addr: int  # 68K 地址
    size: int = 1
    verified: bool = False
    note: str = ""

    @property
    def offset(self) -> int:
        return self.addr - 0x100000


# KOF98 候选地址（全部待验证）
KOF98_CANDIDATES: dict[str, MemAddress] = {
    "p1_hp": MemAddress("p1_hp", 0x108239, 1, False, "1P 血量（金手指来源：KOF98）"),
    "p2_hp": MemAddress("p2_hp", 0x108439, 1, False, "2P 血量（金手指来源：KOF98）"),
}

# KOF97 已实测（2026-12-28，NeoGeoLauncher 0.16 F5 存档 → NGLSTATE → 68K 工作 RAM，
# 与截图血条/角色像素位置/倒计时数字逐项对照，见 ai_fighter/nglstate.py）
KOF97_VERIFIED: dict[str, MemAddress] = {
    "p1_hp": MemAddress("p1_hp", 0x1082AA, 2, True, "1P 血量 0..103（满血 103）"),
    "p2_hp": MemAddress("p2_hp", 0x1084AA, 2, True, "2P 血量"),
    "p1_x": MemAddress("p1_x", 0x10818A, 2, True, "1P 世界 X（像素）"),
    "p1_screen_x": MemAddress("p1_screen_x", 0x108196, 2, True, "1P 屏幕 X（镜头内）"),
    "p1_y": MemAddress("p1_y", 0x108198, 2, True, "1P Y（地面 216，跳起变小）"),
    "p2_x": MemAddress("p2_x", 0x10838A, 2, True, "2P 世界 X"),
    "p2_screen_x": MemAddress("p2_screen_x", 0x108396, 2, True, "2P 屏幕 X"),
    "p2_y": MemAddress("p2_y", 0x108398, 2, True, "2P Y"),
    "timer": MemAddress("timer", 0x10A8AC, 2, True, "高字节回合倒计时 BCD，低字节秒内帧计数"),
}

KOF97_CANDIDATES: dict[str, MemAddress] = dict(KOF97_VERIFIED)

# KOF97 在 FBNeo libretro（无头内核，neogeo.zip BIOS）下的字段（2026-12-28 实测，见 ai_fighter/kof97_fb.py）。
# 和 NeoGeoLauncher 的 NGLSTATE 快照不是同一套偏移（差约 0x71~0x73），别混用：
# 血量是**单字节**（0x108238 / 0x108438），0x108237 是别的标志位（0/253 跳动），别当 u16 读。
KOF97_FBNEO: dict[str, MemAddress] = {
    "p1_hp": MemAddress("p1_hp", 0x108238, 1, True, "1P 血量 0..103（单字节）"),
    "p2_hp": MemAddress("p2_hp", 0x108438, 1, True, "2P 血量（单字节）"),
    "p1_x": MemAddress("p1_x", 0x108117, 2, True, "1P 世界 X"),
    "p1_screen_x": MemAddress("p1_screen_x", 0x108123, 2, True, "1P 屏幕 X"),
    "p1_y": MemAddress("p1_y", 0x108125, 2, True, "1P Y（地面 216）"),
    "p2_x": MemAddress("p2_x", 0x108317, 2, True, "2P 世界 X"),
    "p2_screen_x": MemAddress("p2_screen_x", 0x108323, 2, True, "2P 屏幕 X"),
    "p2_y": MemAddress("p2_y", 0x108325, 2, True, "2P Y"),
    "timer": MemAddress("timer", 0x10A83B, 1, True, "回合倒计时 BCD 秒（0x45=45s）；0x10A83A 是秒内倒计帧"),
}

CANDIDATES_BY_GAME = {"kof98": KOF98_CANDIDATES, "kof97": KOF97_CANDIDATES}


def candidates(game: str) -> dict[str, MemAddress]:
    return CANDIDATES_BY_GAME.get(game.lower(), {})