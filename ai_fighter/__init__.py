"""AI-Fighter 包入口。

导出符号按需加载（PEP 562）：只 import 子模块（如 ai_fighter.window_chrome、ai_fighter.arena）
时不再顺带加载 libretro_core / neogeo 等重模块，避免拖慢 AI 擂台主界面和中间的街机待机外壳。
"""

from importlib import import_module

_EXPORTS = {
    "Frame": "libretro_core",
    "LibretroCore": "libretro_core",
    "LibretroCoreError": "libretro_core",
    "MEMORY_SYSTEM_RAM": "libretro_core",
    "N_ACTIONS": "neogeo",
    "NeoGeoEnv": "neogeo",
    "action_id": "neogeo",
    "decode_action": "neogeo",
    "pad_mask": "neogeo",
    "parse_script": "neogeo",
}

__all__ = [
    "Frame",
    "LibretroCore",
    "LibretroCoreError",
    "MEMORY_SYSTEM_RAM",
    "NeoGeoEnv",
    "N_ACTIONS",
    "pad_mask",
    "action_id",
    "decode_action",
    "parse_script",
]
__version__ = "0.1.0"


def __getattr__(name: str):
    mod_name = _EXPORTS.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{mod_name}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
