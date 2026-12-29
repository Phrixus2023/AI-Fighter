"""冒烟测试：验证 libretro 驱动能初始化内核、跑帧、拿画面、存读档、读内存。

用法：
    .venv\\Scripts\\python.exe scripts\\smoke_test.py

不依赖任何商业 ROM：
1. 用 2048 内核（无需游戏文件）跑通 初始化 → 加载 → 跑帧 → 存 PNG → 即时存档 → 输入；
2. 只做 FBNeo 内核的初始化与系统信息检查（加载 ROM 需要拳皇 ROM，见 scripts\\run_rom.py）。
"""

from __future__ import annotations

import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_fighter.libretro_core import (  # noqa: E402
    JOYPAD_DOWN,
    JOYPAD_LEFT,
    JOYPAD_RIGHT,
    JOYPAD_START,
    JOYPAD_UP,
    LibretroCore,
)


def ensure_2048_core() -> Path:
    vendor = ROOT / "vendor"
    dll = vendor / "2048_libretro.dll"
    if not dll.exists():
        z = vendor / "2048_libretro.dll.zip"
        with zipfile.ZipFile(z) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".dll"):
                    with open(dll, "wb") as f:
                        f.write(zf.read(name))
                    break
    return dll


def test_2048() -> None:
    core_path = ensure_2048_core()
    out_dir = ROOT / "out"
    out_dir.mkdir(exist_ok=True)
    logs: list[str] = []
    with LibretroCore(core_path, log=logs.append) as core:
        info = core.system_info()
        print("[2048] library:", info.library_name.decode(), info.library_version.decode())
        print("[2048] valid_extensions:", info.valid_extensions, "need_fullpath:", info.need_fullpath)
        core.load(None)
        av = core.av_info
        print(f"[2048] geometry {av.geometry.base_width}x{av.geometry.base_height}, fps={av.timing.fps:.3f}")
        print("[2048] 选项默认值:", {k: v for k, v in list(core.core_defaults.items())[:8]})

        # 先跑 10 帧让画面稳定
        for _ in range(10):
            core.run_frame()
        f0 = core.frame
        assert f0 is not None, "没有收到画面帧"
        rgb0 = f0.to_rgb()
        print("[2048] 第 10 帧:", f0.width, "x", f0.height, "pitch", f0.pitch,
              "fmt", f0.fmt, "rgb", rgb0.shape, rgb0.dtype, "mean", round(float(rgb0.mean()), 2))
        f0.save_png(out_dir / "smoke_2048_f0.png")

        # 即时存档 → 跑一段带输入的帧 → 读档 → 重跑同样的帧，画面应逐像素一致
        st = core.save_state()
        print("[2048] 即时存档字节数:", len(st))
        seq = [JOYPAD_RIGHT, JOYPAD_RIGHT, JOYPAD_DOWN, JOYPAD_RIGHT, JOYPAD_START, JOYPAD_UP, JOYPAD_LEFT]
        for m in seq:
            core.set_pads(1 << m, 0)
            core.run_frame()
        a = core.frame.to_rgb().copy()
        core.frame.save_png(out_dir / "smoke_2048_after_input.png")
        core.load_state(st)
        core.set_pads(0, 0)
        core.run_frame()  # 读档后核心第一帧可能重绘，先跳过
        for m in seq:
            core.set_pads(1 << m, 0)
            core.run_frame()
        b = core.frame.to_rgb().copy()
        same = (a == b).all()
        print("[2048] 读档重放画面逐像素一致:", same)
        assert same, "存档/读档后重放结果不一致"
        print("[2048] 内存块:", [(x.name, hex(x.start), x.length) for x in core.memory_blocks])
        print("[2048] 日志条数:", len(logs))
        for line in logs[:5]:
            print("   log:", line)


def test_fbneo_init() -> None:
    dll = ROOT / "vendor" / "fbneo" / "fbneo_libretro.dll"
    if not dll.exists():
        print("[fbneo] 内核不存在，跳过")
        return
    logs: list[str] = []
    with LibretroCore(dll, system_dir=ROOT / "roms", save_dir=ROOT / "out",
                      log=logs.append) as core:
        info = core.system_info()
        print("[fbneo] library:", info.library_name.decode(), "|", info.library_version.decode())
        print("[fbneo] valid_extensions:", info.valid_extensions.decode(), "| need_fullpath:", info.need_fullpath)
        print("[fbneo] 注册的核心选项默认值条数:", len(core.core_defaults))
        for k, v in list(core.core_defaults.items())[:12]:
            print(f"   {k} = {v}")
        print("[fbneo] 初始化成功（未加载 ROM）")


def main() -> None:
    t0 = time.perf_counter()
    test_2048()
    test_fbneo_init()
    print(f"\n全部通过，用时 {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()