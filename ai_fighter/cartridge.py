"""卡带（ROM）管理：像插卡一样加载/切换游戏。

职责：
  - 扫描项目 roms/ 目录 + 用户手动“插入”的外部 ROM 路径，生成卡带清单；
  - 识别系统与内核（FBNeo 街机 .zip / NES .nes）以及对应的 AI 适配器；
  - 记录当前插在机台上的卡带（saves/cartridges.json）；
  - 提供通用 libretro 运行环境（没有专属 AI 适配器的 ROM 也能加载运行）。

AI 适配器（不是所有 ROM 都能让 AI 打）：
  - kof97  ：完整适配（KOF97FBEnv / KOF97FBBot / 主动选人选顺序 / AI·CPU·真人 / 擂台）
  - stb    ：Super Tilt Bro（NES）基础适配（环境 STBEnv）
  - generic-fbneo / generic-nes：仅通用运行（真人键盘操控，游戏内 CPU 由 ROM 自己控制），
    AI 选项不可用——会明确提示而不是假装能打。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROMS_DIR = ROOT / "roms"
SAVES_DIR = ROOT / "saves"
REG_PATH = SAVES_DIR / "cartridges.json"

FBNEO_CORE = ROOT / "vendor" / "fbneo" / "fbneo_libretro.dll"
FCEUMM_CORE = ROOT / "vendor" / "nes" / "fceumm_libretro.dll"

# 已知卡带标题（其余用文件名）
TITLES = {
    "kof97": "拳皇97 · THE KING OF FIGHTERS '97",
    "kof98": "拳皇98 · THE KING OF FIGHTERS '98",
    "kof99": "拳皇99 · THE KING OF FIGHTERS '99",
    "kof2000": "拳皇2000 · THE KING OF FIGHTERS 2000",
    "kof2002": "拳皇2002 · THE KING OF FIGHTERS 2002",
    "stb_igbik": "Super Tilt Bro（开源 NES 格斗）",
}

# AI 适配器说明（给 UI 展示）
ADAPTER_INFO = {
    "kof97": {
        "label": "拳皇97 专属适配器",
        "p1_modes": ["AI", "CPU", "真人"],
        "p2_modes": ["AI", "CPU", "真人"],
        "ai": True,
        "ai_kit": ["builtin", "http"],
        "note": "AI 支持内置自适应规则 AI / OpenAI 兼容 HTTP 模型；2P CPU 为游戏内置 CPU；1P CPU 为本地规则引擎代打（KOF97 原生 CPU 固定在 2P 位）；真人走键盘",
    },
    "stb": {
        "label": "Super Tilt Bro（NES）基础适配",
        "p1_modes": ["真人"],
        "p2_modes": ["真人"],
        "ai": False,
        "ai_kit": [],
        "note": "当前只做通用运行：进入对战后 P1/P2 键盘操控；AI 尚未适配该卡带",
    },
    "generic-fbneo": {
        "label": "通用 FBNeo 街机运行",
        "p1_modes": ["真人"],
        "p2_modes": ["CPU", "真人"],
        "ai": False,
        "ai_kit": [],
        "note": "通用运行：1P 真人键盘操控；2P 选 CPU = 不向 2P 手柄送键（对手由 ROM 自带 AI/演示控制）；AI 适配器目前仅 KOF97 已实现（KOF98 等需另写 RAM/AI 适配）",
    },
    "generic-nes": {
        "label": "通用 NES 运行",
        "p1_modes": ["真人"],
        "p2_modes": ["CPU", "真人"],
        "ai": False,
        "ai_kit": [],
        "note": "通用运行：1P 真人键盘操控；2P 选 CPU = 不送 2P 键；AI 尚未适配该卡带",
    },
}


def _load_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path: Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def bios_dir_for(rom_path: str | Path) -> Path:
    """FBNeo 的 system_dir：优先 ROM 同目录（里面有 neogeo.zip 就用它），否则项目 roms/。"""
    p = Path(rom_path).resolve()
    if (p.parent / "neogeo.zip").is_file():
        return p.parent
    return ROMS_DIR


def detect_cartridge(path: str | Path, cart_id: str | None = None) -> dict:
    """识别一个 ROM 文件属于哪个系统/内核/适配器；不支持的格式抛 ValueError。"""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"ROM 文件不存在：{p}")
    suf = p.suffix.lower()
    stem = p.stem
    low = stem.lower()
    if suf == ".zip":
        if low in ("neogeo", "neogeo_bios") or "bios" in low:
            raise ValueError("neogeo.zip 是 Neo Geo BIOS，不是可插的游戏卡带")
        adapter = "kof97" if low == "kof97" or low.startswith("kof97.") else "generic-fbneo"
        system = "fbneo"
        core = str(FBNEO_CORE)
        system_name = "街机 · FBNeo"
    elif suf == ".nes":
        adapter = "stb" if ("stb" in low or "tilt" in low) else "generic-nes"
        system = "nes"
        core = str(FCEUMM_CORE)
        system_name = "NES · FCEUmm"
    else:
        raise ValueError(f"暂不支持该 ROM 格式 {suf}（目前支持 .zip FBNeo 街机集 / .nes NES）")

    if not Path(core).is_file():
        raise FileNotFoundError(f"缺少内核文件：{core}")

    cid = cart_id or low.replace(" ", "_")
    if adapter == "kof97":
        title = TITLES.get("kof97")
    else:
        title = TITLES.get(low, stem)
    info = ADAPTER_INFO[adapter]
    cart = {
        "id": cid,
        "path": str(p),
        "filename": p.name,
        "title": title,
        "system": system,
        "system_name": system_name,
        "core": core,
        "adapter": adapter,
        "adapter_label": info["label"],
        "p1_modes": list(info["p1_modes"]),
        "p2_modes": list(info["p2_modes"]),
        "ai": bool(info["ai"]),
        "ai_kit": list(info["ai_kit"]),
        "note": info["note"],
    }
    if system == "fbneo":
        need_bios = bios_dir_for(p) / "neogeo.zip"
        cart["can_load"] = need_bios.is_file()
        cart["load_note"] = "" if cart["can_load"] else "缺少 neogeo.zip（Neo Geo BIOS），请放到 ROM 同目录或项目 roms\\ 下"
    else:
        cart["can_load"] = True
        cart["load_note"] = ""
    if adapter not in ("kof97",) and cart["can_load"]:
        cart["load_note"] = info["note"]
    return cart


def _scan_files() -> list[Path]:
    out: list[Path] = []
    if ROMS_DIR.is_dir():
        for p in sorted(ROMS_DIR.rglob("*")):
            if p.is_file() and p.suffix.lower() in (".zip", ".nes"):
                if p.stem.lower() in ("neogeo", "neogeo_bios") or "bios" in p.stem.lower():
                    continue
                out.append(p.resolve())
    return out


def load_registry() -> dict:
    data = _load_json(REG_PATH, None)
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", 1)
    data.setdefault("added", {})
    data.setdefault("hidden", [])
    data.setdefault("active", None)
    return data


def save_registry(data: dict) -> None:
    _save_json(REG_PATH, data)


def list_cartridges() -> list[dict]:
    """返回所有可用卡带（扫描 roms/ + 用户插入的外部 ROM），按 id 去重，外部插入的同 id ROM 优先。"""
    reg = load_registry()
    hidden = set(reg.get("hidden") or [])
    by_id: dict[str, dict] = {}

    def make(p: Path, cid: str | None = None) -> dict | None:
        try:
            cart = detect_cartridge(p, cid)
        except Exception:
            return None
        if cart["id"] in hidden:
            return None
        cart["in_roms"] = str(p.resolve()).startswith(str(ROMS_DIR.resolve()))
        cart["external"] = not cart["in_roms"]
        return cart

    for p in _scan_files():
        cart = make(p)
        if cart is not None and cart["id"] not in by_id:
            by_id[cart["id"]] = cart
    for cid, path in (reg.get("added") or {}).items():
        p = Path(path)
        if p.is_file():
            cart = make(p, cid)
            if cart is not None:
                by_id[cart["id"]] = cart
    carts = list(by_id.values())
    # 优先把 kof97 排最前，其余按 id
    carts.sort(key=lambda c: (0 if c["adapter"] == "kof97" else 1, c["id"]))
    return carts


def add_rom_file(path: str | Path) -> dict:
    """插入一张外部卡带（只登记路径，不复制/不改动你的 ROM 文件）。"""
    p = Path(path).resolve()
    cart = detect_cartridge(p)
    reg = load_registry()
    reg["added"][cart["id"]] = str(p)
    hidden = set(reg.get("hidden") or [])
    hidden.discard(cart["id"])
    reg["hidden"] = sorted(hidden)
    reg["active"] = cart["id"]
    save_registry(reg)
    cart["in_roms"] = str(p).startswith(str(ROMS_DIR.resolve()))
    cart["external"] = not cart["in_roms"]
    return cart


def remove_cartridge(cid: str) -> None:
    """从卡带架移除（仅隐藏/取消登记，不删除磁盘上的 ROM 文件）。"""
    reg = load_registry()
    reg["added"].pop(cid, None)
    hidden = set(reg.get("hidden") or [])
    hidden.add(cid)
    reg["hidden"] = sorted(hidden)
    if reg.get("active") == cid:
        reg["active"] = None
    save_registry(reg)


def set_active(cid: str) -> dict:
    reg = load_registry()
    reg["active"] = cid
    hidden = set(reg.get("hidden") or [])
    hidden.discard(cid)
    reg["hidden"] = sorted(hidden)
    save_registry(reg)
    cart = get_cartridge(cid)
    if cart is None:
        raise ValueError(f"卡带架里没有 {cid}")
    return cart


def get_cartridge(cid: str | None) -> dict | None:
    if not cid:
        return None
    for c in list_cartridges():
        if c["id"] == cid:
            return c
    return None


def active_cartridge() -> dict | None:
    """当前插在机台上的卡带；记录失效时回退到列表第一张。"""
    reg = load_registry()
    carts = list_cartridges()
    if not carts:
        return None
    for c in carts:
        if c["id"] == reg.get("active"):
            return c
    # 默认优先 KOF97
    for c in carts:
        if c["adapter"] == "kof97":
            return c
    return carts[0]


def cart_summary(cart: dict | None) -> str:
    if not cart:
        return "未插卡带"
    return f"{cart['title']} · {cart['system_name']} · {cart['adapter_label']}"


class GenericCartridgeEnv:
    """通用 libretro 卡带运行环境（没有专属适配器时用：原始帧 + 手柄位掩码）。"""

    def __init__(self, cart: dict, collect_audio: bool = False) -> None:
        from .libretro_core import LibretroCore, MEMORY_SYSTEM_RAM

        if not cart.get("can_load", True):
            raise RuntimeError(cart.get("load_note") or "卡带无法加载")
        self.cart = cart
        self.system_dir = bios_dir_for(cart["path"]) if cart["system"] == "fbneo" else (
            Path(cart["path"]).parent if Path(cart["path"]).parent.is_dir() else ROMS_DIR)
        self.core = LibretroCore(
            Path(cart["core"]),
            system_dir=self.system_dir,
            save_dir=SAVES_DIR,
            options={},
            log=None,
        )
        try:
            self.core.load(Path(cart["path"]))
        except Exception:
            self.core.close()
            raise
        self.core.collect_audio = bool(collect_audio)
        try:
            self.ram_size = self.core.memory(MEMORY_SYSTEM_RAM)[1]
        except Exception:
            self.ram_size = 0

    @property
    def frame(self):
        return self.core.frame

    def step(self, p1_mask: int = 0, p2_mask: int = 0, frames: int = 1):
        self.core.set_pads(int(p1_mask), int(p2_mask))
        f = None
        for _ in range(max(1, int(frames))):
            f = self.core.run_frame()
        return f

    def reset(self) -> None:
        self.core.reset()

    def close(self) -> None:
        self.core.close()

    def __enter__(self) -> "GenericCartridgeEnv":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def ensure_default_registry() -> None:
    """首次启动时把当前卡带架写一份（不覆盖已有记录）。"""
    if not REG_PATH.exists():
        reg = load_registry()
        act = active_cartridge()
        if act:
            reg["active"] = act["id"]
        save_registry(reg)