"""NeoGeoLauncher（现成模拟器，免 BIOS，静态重编译原生运行）的自动化封装。

定位：不依赖 BIOS 的“现成模拟器”路线 —— 比 FBNeo 省事，但只有
「窗口截图 + 键盘注入」黑盒能力（无 RAM 读取 / 无按帧步进 / 无即时存档 API）。

依赖：PIL.ImageGrab（pillow 已装）；只在 Windows 可用。
默认键位（NeoGeoLauncher 手册）：
    P1: 方向键=移动；A/S/D/F = 街机 A/B/C/D；Enter=START；Backspace=SELECT；5=投币
"""
from __future__ import annotations

import ctypes
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER_DIR = ROOT / "tools" / "NeoGeoLauncher"
LAUNCHER_EXE = LAUNCHER_DIR / "neogeo-launcher.exe"
WINDOW_TITLE = "Neo Geo Launcher"

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

# 键名 → 虚拟键码（默认键位）
VK = {
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "A": 0x41, "B": 0x42, "C": 0x43, "D": 0x44,          # 街机 A/B/C/D
    "START": 0x0D, "SELECT": 0x08, "COIN": 0x35,          # Enter / Backspace / 5
    "ESC": 0x1B, "F5": 0x74, "F8": 0x77, "F12": 0x7B,
}


def vk_of(key: str) -> int:
    """键名 → 虚拟键码；支持任意单字母/单数字（如 'S'、'5'）。"""
    if key in VK:
        return VK[key]
    if len(key) == 1 and key.isalnum():
        return ord(key.upper())
    raise KeyError(key)


def _find_windows(title: str) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def _cb(h, _l):
        if user32.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(h, buf, 256)
            if buf.value == title:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                found.append((int(h), int(pid.value)))
        return True

    user32.EnumWindows(_cb, 0)
    return found


class NeoGeoLauncherEnv:
    """驱动已打开的 NeoGeoLauncher 窗口：发键、截窗口。"""

    def __init__(self, title: str = WINDOW_TITLE) -> None:
        wins = _find_windows(title)
        if not wins:
            raise RuntimeError("没找到 Neo Geo Launcher 窗口：先用 launch() 或手动打开")
        self.hwnd, self.pid = wins[0]

    # ---------- 启动 ----------
    @staticmethod
    def launch(rom: str | Path, *extra_args: str, wait: float = 4.0) -> subprocess.Popen:
        """用命令行直接启动一个游戏（kof97.zip 等），返回 Popen。"""
        cmd = [str(LAUNCHER_EXE), str(Path(rom).resolve()), *extra_args]
        proc = subprocess.Popen(cmd, cwd=str(LAUNCHER_DIR))
        time.sleep(wait)
        return proc

    # ---------- 窗口 ----------
    def focus(self) -> bool:
        """把游戏窗口切到前台并确认成功（Windows 前台锁会让 SetForegroundWindow 静默失败）。"""
        if user32.GetForegroundWindow() == self.hwnd:
            return True
        kernel32 = ctypes.windll.kernel32
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        tgt_tid = user32.GetWindowThreadProcessId(self.hwnd, None)
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        if tgt_tid:
            user32.AttachThreadInput(cur_tid, tgt_tid, True)
        user32.ShowWindow(self.hwnd, 9)  # SW_RESTORE
        user32.BringWindowToTop(self.hwnd)
        user32.SetForegroundWindow(self.hwnd)
        user32.SetFocus(self.hwnd)
        if fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        if tgt_tid:
            user32.AttachThreadInput(cur_tid, tgt_tid, False)
        time.sleep(0.12)
        if user32.GetForegroundWindow() != self.hwnd:
            # 兜底：模拟按一下 Alt 解锁前台限制后再切
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(self.hwnd)
            time.sleep(0.12)
        return user32.GetForegroundWindow() == self.hwnd

    def post_key(self, key: str, hold: float = 0.08) -> None:
        """向窗口投递 WM_KEYDOWN/WM_KEYUP（实测 SDL 对 keybd_event 的方向键/字母键有漏收，
        改投消息带正确的 scan code + 扩展位后菜单/游戏都能收到）。"""
        vk = vk_of(key)
        sc = user32.MapVirtualKeyW(vk, 0) & 0xFF
        ext = 1 << 24 if key in self.EXT_KEYS else 0
        down = 1 | (sc << 16) | ext
        up = down | 0xC0000000
        user32.PostMessageW(self.hwnd, 0x0100, vk, down)
        time.sleep(hold)
        user32.PostMessageW(self.hwnd, 0x0101, vk, up)
        time.sleep(0.05)

    def rect(self) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        return (r.left, r.top, r.right, r.bottom)

    def screenshot(self) -> Image.Image:
        """截当前窗口（含边框）。"""
        l, t, r, b = self.rect()
        return ImageGrab.grab(bbox=(l, t, r, b)).convert("RGB")

    def shot(self, path: str | Path) -> Image.Image:
        img = self.screenshot()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        return img

    # ---------- 键盘 ----------
    EXT_KEYS = {"UP", "DOWN", "LEFT", "RIGHT"}  # 方向键是扩展键（lParam bit24）

    def key_down(self, key: str) -> None:
        vk = vk_of(key)
        sc = user32.MapVirtualKeyW(vk, 0) & 0xFF
        ext = 1 << 24 if key in self.EXT_KEYS else 0
        user32.PostMessageW(self.hwnd, 0x0100, vk, 1 | (sc << 16) | ext)

    def key_up(self, key: str) -> None:
        vk = vk_of(key)
        sc = user32.MapVirtualKeyW(vk, 0) & 0xFF
        ext = 1 << 24 if key in self.EXT_KEYS else 0
        user32.PostMessageW(self.hwnd, 0x0101, vk, (1 | (sc << 16) | ext) | 0xC0000000)

    def press(self, key: str, hold: float = 0.08, wait: float = 0.35) -> None:
        """按一下键：先尽量把窗口切到前台（SDL 只接受带焦点的窗口的按键消息），再投递按下/抬起。"""
        self.focus()
        self.post_key(key, hold)
        time.sleep(wait)

    def hold(self, keys: str | list[str], seconds: float) -> None:
        """同时按住若干键（空格分隔字符串或列表），保持 seconds 秒后松开。"""
        ks = keys.split() if isinstance(keys, str) else list(keys)
        self.focus()
        for k in ks:
            self.key_down(k)
        time.sleep(seconds)
        for k in reversed(ks):
            self.key_up(k)
        time.sleep(0.05)
