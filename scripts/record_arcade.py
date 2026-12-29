"""录屏：把「AI-FIGHTER 街机厅」窗口的客户区（招牌 + 街机屏幕 + 两个手柄面板，不含 Windows 标题栏）录成 MP4。

原理：每帧用 Win32 GDI（屏幕 DC → BitBlt → GetDIBits，约 20ms/帧）截窗口客户区，
原始 bgr0 帧通过管道喂给 ffmpeg（libx264 / yuv420p / CRF 20 / faststart），录完自动收尾。
独立进程录屏，不占街机窗口的帧时间。窗口挪了也跟得上（定时重认窗口坐标）。
（PIL.ImageGrab 抓 680×858 要约 75ms/帧，只够 12fps，所以没用它做主力，仅作 GDI 失败时的兜底。）

用法:
    python scripts/record_arcade.py                        # 录 20 秒、30fps → out/kof97_fb/arcade_<时间>.mp4
    python scripts/record_arcade.py --seconds 10 --out out/kof97_fb/clip.mp4
    python scripts/record_arcade.py --seconds 0            # 一直录，Ctrl+C 停（会正常封口）
    python scripts/record_arcade.py --seconds 8 --gif      # 顺便再存一份 GIF
    # 带声音录屏（街机窗口要先加 --audio-port 18770 启动，会广播 PCM 音频）：
    python scripts/arcade_kof97_fb.py --p2-ai --audio-port 18770
    python scripts/record_arcade.py --seconds 20 --audio-port 18770
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

AUDIO_RATE = 47995   # FBNeo 内核实际输出采样率（av_info: 47994.98Hz）
AUDIO_CH = 2         # s16le 立体声
AUDIO_BPS = 2 * AUDIO_CH

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "out" / "kof97_fb"
FFMPEG_CANDIDATES = [
    "ffmpeg",
    r"C:\ffmpeg-master-latest-win64-gpl\bin\ffmpeg.exe",
    r"C:\ffmpeg\bin\ffmpeg.exe",
]

u = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


class _BMIH(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class FastGrab:
    """GDI 屏幕抓取：BitBlt(屏幕DC→内存DC) + GetDIBits → 原始 bgr0（B,G,R,X）字节。"""

    def __init__(self) -> None:
        self.gdi = ctypes.windll.gdi32
        self.u = ctypes.windll.user32
        p = ctypes.c_void_p
        self.u.GetDC.restype = p
        self.u.GetDC.argtypes = [p]
        self.gdi.CreateCompatibleDC.restype = p
        self.gdi.CreateCompatibleDC.argtypes = [p]
        self.gdi.CreateCompatibleBitmap.restype = p
        self.gdi.CreateCompatibleBitmap.argtypes = [p, ctypes.c_int, ctypes.c_int]
        self.gdi.SelectObject.restype = p
        self.gdi.SelectObject.argtypes = [p, p]
        self.gdi.BitBlt.argtypes = [p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    p, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
        self.gdi.GetDIBits.argtypes = [p, p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_uint]
        self.gdi.DeleteObject.argtypes = [p]
        self.gdi.DeleteDC.argtypes = [p]
        self.hdc_scr = self.u.GetDC(0)
        self.hdc_mem = None
        self.hbmp = None
        self.size = None
        self.bmi = None
        self.buf = None

    def _ensure(self, w: int, h: int) -> None:
        if self.size == (w, h):
            return
        if self.hbmp:
            self.gdi.DeleteObject(self.hbmp)
        if self.hdc_mem:
            self.gdi.DeleteDC(self.hdc_mem)
        self.hdc_mem = self.gdi.CreateCompatibleDC(self.hdc_scr)
        self.hbmp = self.gdi.CreateCompatibleBitmap(self.hdc_scr, w, h)
        self.gdi.SelectObject(self.hdc_mem, self.hbmp)
        self.bmi = _BMIH(biSize=40, biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32, biCompression=0)
        self.buf = ctypes.create_string_buffer(w * h * 4)
        self.size = (w, h)

    def grab(self, x: int, y: int, w: int, h: int) -> bytes:
        self._ensure(w, h)
        self.gdi.BitBlt(self.hdc_mem, 0, 0, w, h, self.hdc_scr, x, y, 0x00CC0020 | 0x40000000)
        self.gdi.GetDIBits(self.hdc_mem, self.hbmp, 0, h, self.buf, ctypes.byref(self.bmi), 0)
        return self.buf.raw


def find_ffmpeg() -> str:
    for c in FFMPEG_CANDIDATES:
        p = shutil.which(c) or (c if Path(c).exists() else None)
        if p:
            return p
    raise SystemExit("找不到 ffmpeg：请安装或在 FFMPEG_CANDIDATES 里加路径")


def find_window(keyword: str) -> int:
    hits: list[tuple[int, str]] = []
    tops: list[int] = []

    def cb(h, l):
        if not u.IsWindowVisible(h):
            return True
        tops.append(h)
        buf = ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(h, buf, 256)
        if keyword in buf.value:
            hits.append((h, buf.value))
        return True

    def ccb(h, l):
        # 内嵌进 AI 擂台的街机是子窗口，不会出现在 EnumWindows 顶层列表里，需要再枚举子窗口
        if not u.IsWindowVisible(h):
            return True
        buf = ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(h, buf, 256)
        if keyword in buf.value:
            hits.append((h, buf.value))
        return True

    u.EnumWindows(EnumProc(cb), 0)
    if not hits:
        for th in tops:
            u.EnumChildWindows(th, EnumProc(ccb), 0)
    if not hits:
        raise SystemExit(f"找不到标题含「{keyword}」的可见窗口（先启动 scripts/arcade_kof97_fb.py 或打开 AI 擂台）")
    return hits[0][0]


def client_bbox(hwnd: int) -> tuple[int, int, int, int]:
    """窗口客户区在屏幕上的矩形 (x, y, w, h)，含边框裁剪后的实际像素坐标。"""
    rc = wt.RECT()
    u.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wt.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    w, h = rc.right - rc.left, rc.bottom - rc.top
    # GetClientRect 起点是 (0,0)，ClientToScreen 给出客户区左上角屏幕坐标
    return pt.x, pt.y, w, h


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=20.0, help="录多少秒；0=一直录到 Ctrl+C")
    ap.add_argument("--fps", type=int, default=30, help="采样帧率（抓屏速度够的上限内）")
    ap.add_argument("--out", default=None, help="输出 MP4 路径（默认 out/kof97_fb/arcade_<时间>.mp4）")
    ap.add_argument("--title", default="ARCADE", help="目标窗口标题关键字（默认 ARCADE，避免抓到同为 AI-FIGHTER 的擂台窗口）")
    ap.add_argument("--gif", action="store_true", help="额外存一份同内容的 GIF")
    ap.add_argument("--crf", type=int, default=20, help="x264 质量（越小越清晰/越大文件）")
    ap.add_argument("--audio-port", type=int, default=0,
                    help="从街机窗口的音频广播端口取 PCM 作为音轨（窗口需以 --audio-port N 启动）")
    args = ap.parse_args()

    from PIL import Image

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else OUT_DIR / time.strftime("arcade_%Y%m%d_%H%M%S.mp4")
    if out.suffix.lower() != ".mp4":
        out = out.with_suffix(".mp4")
    out.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg = find_ffmpeg()
    hwnd = find_window(args.title)
    x, y, w, h = client_bbox(hwnd)
    print(f"[rec] 目标窗口 hwnd=0x{hwnd:x}  客户区 {w}x{h} @ ({x},{y})  → {out}", flush=True)

    audio_port = int(args.audio_port)
    audio_pcm_port = 0
    if audio_port > 0:
        # 窗口侧 --audio-port 是「PCM 广播」端口；先探一下它是否在监听
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.6)
        try:
            s.connect(("127.0.0.1", audio_port))
        except OSError:
            raise SystemExit(f"音频端口 {audio_port} 连不上：请用 `--audio-port {audio_port}` 启动 scripts/arcade_kof97_fb.py")
        finally:
            s.close()
        audio_pcm_port = audio_port

    # 输入 bgr0（GDI 抓出来的 32 位 BGRA，BGRX 排列）；填充色补齐偶数宽高
    # 有音轨时：第二个输入是本地 TCP 上的裸 PCM（s16le 立体声 47995Hz），AAC 160k 48k 输出
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr0",
           "-s", f"{w}x{h}", "-r", str(args.fps), "-i", "-"]
    if audio_pcm_port:
        cmd += ["-thread_queue_size", "512", "-f", "s16le", "-ar", str(AUDIO_RATE), "-ac", str(AUDIO_CH),
                "-i", f"tcp://127.0.0.1:{audio_pcm_port}"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(out)]
    if audio_pcm_port:
        print(f"[rec] 音轨：从 127.0.0.1:{audio_pcm_port} 取 PCM（{AUDIO_RATE}Hz 立体声）→ AAC 160k", flush=True)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    grabber = FastGrab()
    total = int(round(args.seconds * args.fps)) if args.seconds > 0 else 0
    period = 1.0 / args.fps
    gif_frames: list = []
    t0 = time.perf_counter()
    n = 0
    grabbed = 0.0
    try:
        while True:
            if total and n >= total:
                break
            target = t0 + n * period
            # 抓屏本身 ~20ms：按 t0 + n/fps 对齐节拍（可提前抓，不准早写，ffmpeg 按顺序吃帧）
            if n % 15 == 0:      # 每 0.5s 重认一次窗口位置（窗口被挪走也跟得上）
                x, y, w, h = client_bbox(hwnd)
            tg = time.perf_counter()
            raw = grabber.grab(x, y, w, h)
            grabbed += time.perf_counter() - tg
            proc.stdin.write(raw)
            if args.gif and n % 2 == 0:
                gif_frames.append(Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1).copy())
            n += 1
            delay = target + period - time.perf_counter()
            if delay > 0.0015:
                time.sleep(delay)
    except KeyboardInterrupt:
        print("[rec] 收到 Ctrl+C，收尾…", flush=True)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        rc = proc.wait()

    el = time.perf_counter() - t0
    if rc != 0:
        raise SystemExit(f"ffmpeg 退出码 {rc}，录制失败")
    size_mb = out.stat().st_size / 1024 / 1024
    print(f"[rec] 完成：{n} 帧 / {el:.1f}s（实际 {n / el:.1f} fps，抓屏平均 {grabbed / max(n,1) * 1000:.1f} ms/帧）"
          f"  {size_mb:.2f} MB  →  {out}", flush=True)

    if args.gif and gif_frames:
        gif_path = out.with_suffix(".gif")
        gif_frames[0].save(gif_path, save_all=True, append_images=gif_frames[1:],
                           duration=int(1000 * period * 2), loop=0, optimize=True)
        print(f"[rec] GIF（半帧率）：{gif_path}  {gif_path.stat().st_size / 1024 / 1024:.2f} MB", flush=True)


if __name__ == "__main__":
    main()