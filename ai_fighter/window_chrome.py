"""无边框窗口（去掉系统标题栏）公共辅助：拖动、最小化、最大化/还原、保留任务栏按钮。

Tk 的 overrideredirect(True) 去掉 Windows 原生标题栏后窗口默认不会出现在任务栏，
这里在 Win32 下补上 WS_EX_APPWINDOW 并重新显示一次让任务栏按钮生成；最小化用
ShowWindow(SW_MINIMIZE)，任务栏点击即可还原。非 Windows 环境退化为普通 iconify。
"""
from __future__ import annotations

import ctypes
import sys
import tkinter as tk

GWL_EXSTYLE = -20
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
SW_HIDE = 0
SW_SHOW = 5
SW_MINIMIZE = 6
SPI_GETWORKAREA = 0x0030
GWLP_HWNDPARENT = -8
GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020


def _user32():
    return ctypes.windll.user32


def hwnd_of(root: tk.Misc) -> int:
    """拿到 Tk 顶层窗口在 Windows 上的真实 HWND（优先 wm_frame 的 wrapper）。"""
    try:
        f = root.wm_frame()
        if f and f not in ("0x0", "0"):
            return int(f, 16)
    except Exception:
        pass
    return int(root.winfo_id())


def make_borderless(root: tk.Tk) -> None:
    """去掉系统标题栏与边框；窗口标题仍保留（录制脚本等按标题找窗口不受影响）。"""
    root.overrideredirect(True)


def finalize_borderless(root: tk.Tk) -> None:
    """在窗口已完成尺寸/定位后调用：补任务栏按钮（避免 overrideredirect 窗口从任务栏消失）。"""
    root.update_idletasks()
    if sys.platform != "win32":
        return
    try:
        u = _user32()
        hwnd = hwnd_of(root)
        ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex = (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        if root.state() != "withdrawn":
            root.update_idletasks()
            geom = root.geometry()
            # 重新 show 一次让任务栏重新登记窗口按钮；show 后 Tk 会把无边框窗挪回默认级联位置，强制恢复几何
            u.ShowWindow(hwnd, SW_HIDE)
            u.ShowWindow(hwnd, SW_SHOW)
            for _ in range(2):
                root.update_idletasks()
                root.geometry(geom)
                root.update()
    except Exception:
        pass


def minimize_window(root: tk.Tk) -> None:
    """最小化无边框窗口（任务栏仍保留按钮，点击可还原）。"""
    if sys.platform == "win32":
        try:
            _user32().ShowWindow(hwnd_of(root), SW_MINIMIZE)
            return
        except Exception:
            pass
    try:
        root.iconify()
    except Exception:
        pass


def work_area() -> tuple[int, int, int, int]:
    """Windows 主屏可用工作区（不含任务栏）：(left, top, right, bottom)。"""
    if sys.platform == "win32":
        try:
            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
            rc = RECT()
            if _user32().SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rc), 0):
                return int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)
        except Exception:
            pass
    sw, sh = root_screen_size()
    return 0, 0, sw, sh


def client_size(hwnd: int) -> tuple[int, int]:
    """窗口客户区宽高；失败返回 (0, 0)。"""
    if sys.platform != "win32" or not hwnd:
        return 0, 0
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        rc = RECT()
        if _user32().GetClientRect(hwnd, ctypes.byref(rc)):
            return int(rc.right - rc.left), int(rc.bottom - rc.top)
    except Exception:
        pass
    return 0, 0


def embed_child_window(child_hwnd: int, parent_hwnd: int, x: int, y: int,
                       w: int, h: int) -> bool:
    """把独立顶层窗口变成 parent 的内部子窗口（同一窗口内嵌，任务栏只留 parent）。"""
    if sys.platform != "win32":
        return False
    try:
        u = _user32()
        u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_uint
        u.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint]
        u.SetWindowLongW.restype = ctypes.c_uint
        style = u.GetWindowLongW(ctypes.c_void_p(child_hwnd), GWL_STYLE) & 0xFFFFFFFF
        style = ((style & ~WS_POPUP) | WS_CHILD | WS_VISIBLE) & 0xFFFFFFFF
        u.SetWindowLongW(ctypes.c_void_p(child_hwnd), GWL_STYLE, style)
        ex = u.GetWindowLongW(ctypes.c_void_p(child_hwnd), GWL_EXSTYLE) & 0xFFFFFFFF
        ex = (ex & ~(WS_EX_APPWINDOW | WS_EX_TOOLWINDOW)) & 0xFFFFFFFF
        u.SetWindowLongW(ctypes.c_void_p(child_hwnd), GWL_EXSTYLE, ex)
        u.SetParent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.SetParent.restype = ctypes.c_void_p
        u.SetParent(ctypes.c_void_p(child_hwnd), ctypes.c_void_p(parent_hwnd))
        move_child_window(child_hwnd, x, y, w, h)
        # 新嵌入的对局窗口放到同层级兄弟窗口最上面（下面可能还留着待机街机窗口，先盖住再收掉，避免黑屏空档）
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SetWindowPos.restype = ctypes.c_int
        u.SetWindowPos(ctypes.c_void_p(child_hwnd), None, 0, 0, 0, 0,
                       SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        return True
    except Exception as _e:
        import sys as _sys
        print("[window_chrome] embed_child_window failed:", repr(_e), file=_sys.stderr)
        return False


def move_child_window(child_hwnd: int, x: int, y: int, w: int, h: int) -> bool:
    """把内嵌子窗口移动到父窗口客户区坐标 (x, y) 并保持 w×h。"""
    if sys.platform != "win32":
        return False
    try:
        u = _user32()
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SetWindowPos.restype = ctypes.c_int
        u.SetWindowPos(ctypes.c_void_p(child_hwnd), None, int(x), int(y), int(w), int(h),
                       SWP_NOZORDER | SWP_NOACTIVATE)
        return True
    except Exception as _e:
        import sys as _sys
        print("[window_chrome] move_child_window failed:", repr(_e), file=_sys.stderr)
        return False


def round_window_corners(root: tk.Tk, radius: int = 16) -> bool:
    """把无边框顶层窗口的四个外角裁成统一圆角（Win32 SetWindowRgn）。"""
    if sys.platform != "win32":
        return False
    try:
        root.update_idletasks()
        hwnd = hwnd_of(root)
        rc = window_rect(hwnd)
        if not hwnd or not rc:
            return False
        w, h = int(rc[2] - rc[0]), int(rc[3] - rc[1])
        if w <= 2 or h <= 2:
            return False
        u = _user32()
        g = ctypes.windll.gdi32
        g.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
        g.CreateRoundRectRgn.restype = ctypes.c_void_p
        hrgn = g.CreateRoundRectRgn(0, 0, w + 1, h + 1, int(radius) * 2, int(radius) * 2)
        if not hrgn:
            return False
        u.SetWindowRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool]
        u.SetWindowRgn.restype = ctypes.c_int
        if not u.SetWindowRgn(hwnd, hrgn, True):
            g.DeleteObject.argtypes = [ctypes.c_void_p]
            g.DeleteObject(hrgn)
            return False
        return True
    except Exception:
        return False


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Win32 窗口屏幕坐标 (left, top, right, bottom)；无效句柄返回 None。"""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        rc = RECT()
        if not _user32().IsWindow(hwnd) or not _user32().GetWindowRect(hwnd, ctypes.byref(rc)):
            return None
        return int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)
    except Exception:
        return None


def set_owner_window(hwnd: int, owner_hwnd: int) -> bool:
    """把 hwnd 设为 owner_hwnd 的附属窗口：owner 在上层时它保持在 owner 之上，随 owner 最小化/恢复。"""
    if sys.platform != "win32":
        return False
    try:
        u = _user32()
        u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        u.SetWindowLongPtrW.restype = ctypes.c_void_p
        u.SetWindowLongPtrW(ctypes.c_void_p(hwnd), GWLP_HWNDPARENT, ctypes.c_void_p(owner_hwnd))
        return True
    except Exception:
        try:
            _user32().SetWindowLongW(hwnd, GWLP_HWNDPARENT, owner_hwnd)
            return True
        except Exception:
            return False


def root_screen_size() -> tuple[int, int]:
    if sys.platform == "win32":
        try:
            u = _user32()
            return int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))
        except Exception:
            pass
    return 1920, 1080


def toggle_maximize(root: tk.Tk, state: dict) -> bool:
    """在「原尺寸」与「铺满工作区」之间切换；返回当前是否最大化。state 存 restore_geom。"""
    if not state.get("maximized"):
        state["restore_geom"] = root.geometry()
        l, t, r, b = work_area()
        root.geometry(f"{r - l}x{b - t}+{l}+{t}")
        state["maximized"] = True
    else:
        geom = state.get("restore_geom")
        if geom:
            root.geometry(geom)
        state["maximized"] = False
    try:
        root.update_idletasks()
    except Exception:
        pass
    return bool(state["maximized"])


def enable_drag(root: tk.Tk, handles: list[tk.Misc], maximize_state: dict | None = None) -> None:
    """允许按住 handles 里的控件拖动整个无边框窗口（最大化时不拖）。"""
    st: dict = {}

    def press(e) -> None:
        if maximize_state and maximize_state.get("maximized"):
            return
        st["dx"] = int(e.x_root) - root.winfo_x()
        st["dy"] = int(e.y_root) - root.winfo_y()

    def move(e) -> None:
        if "dx" not in st:
            return
        if maximize_state and maximize_state.get("maximized"):
            return
        root.geometry(f"+{int(e.x_root) - st['dx']}+{int(e.y_root) - st['dy']}")

    def release(_e) -> None:
        st.pop("dx", None)
        st.pop("dy", None)

    for w in handles:
        if w is None:
            continue
        w.bind("<ButtonPress-1>", press, add="+")
        w.bind("<B1-Motion>", move, add="+")
        w.bind("<ButtonRelease-1>", release, add="+")