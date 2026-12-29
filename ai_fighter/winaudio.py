"""Windows 声卡播放：ctypes 直接调 winmm 的 waveOut，不需要第三方音频库。

只用最小的几个 API：waveOutOpen / waveOutPrepareHeader / waveOutWrite /
waveOutUnprepareHeader / waveOutReset / waveOutClose / waveOutSetVolume。

用法::

    player = WaveOutPlayer(core.sample_rate)      # 44100/48000/47995 都行
    if player.ok:
        player.write(pcm_s16le_stereo)            # 随时喂，内部按块排队；喂多了自动丢旧数据保实时
    player.close()

打开失败（无声卡、被独占、采样率不支持）不会抛异常：``player.ok`` 为 False，
``player.error`` 记录原因，调用方照常跑游戏，只是没声音。
"""

from __future__ import annotations

import ctypes
import os

WAVE_MAPPER = 0xFFFFFFFF
WHDR_DONE = 0x00000001
_WAVE_FORMAT_PCM = 1


class WAVEFORMATEX(ctypes.Structure):
    # 18 字节，必须 pack=1（否则自然对齐会补到 20）
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", ctypes.c_uint16),
        ("nChannels", ctypes.c_uint16),
        ("nSamplesPerSec", ctypes.c_uint32),
        ("nAvgBytesPerSec", ctypes.c_uint32),
        ("nBlockAlign", ctypes.c_uint16),
        ("wBitsPerSample", ctypes.c_uint16),
        ("cbSize", ctypes.c_uint16),
    ]


class WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", ctypes.c_uint32),
        ("dwBytesRecorded", ctypes.c_uint32),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", ctypes.c_uint32),
        ("dwLoops", ctypes.c_uint32),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


_mm = None
if os.name == "nt":
    try:
        _mm = ctypes.WinDLL("winmm")
        _mm.waveOutOpen.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_uint,
            ctypes.POINTER(WAVEFORMATEX),
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.c_uint,
        ]
        _mm.waveOutOpen.restype = ctypes.c_uint
        _mm.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), ctypes.c_uint]
        _mm.waveOutPrepareHeader.restype = ctypes.c_uint
        _mm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), ctypes.c_uint]
        _mm.waveOutWrite.restype = ctypes.c_uint
        _mm.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), ctypes.c_uint]
        _mm.waveOutUnprepareHeader.restype = ctypes.c_uint
        _mm.waveOutReset.argtypes = [ctypes.c_void_p]
        _mm.waveOutReset.restype = ctypes.c_uint
        _mm.waveOutClose.argtypes = [ctypes.c_void_p]
        _mm.waveOutClose.restype = ctypes.c_uint
        _mm.waveOutSetVolume.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        _mm.waveOutSetVolume.restype = ctypes.c_uint
        _mm.waveOutGetNumDevs.argtypes = []
        _mm.waveOutGetNumDevs.restype = ctypes.c_uint
    except Exception:  # pragma: no cover - 非 Windows / 无 winmm
        _mm = None


def audio_output_count() -> int:
    """系统里的 waveOut 输出设备数（0 表示没有可用声卡输出）。"""
    if _mm is None:
        return 0
    try:
        return int(_mm.waveOutGetNumDevs())
    except Exception:
        return 0


class WaveOutPlayer:
    """流式播放 s16le 立体声 PCM；线程不安全（只在街机窗口主循环里调）。"""

    def __init__(
        self,
        sample_rate: float,
        channels: int = 2,
        bits: int = 16,
        chunk_frames: int = 1024,
        nbuf: int = 4,
    ) -> None:
        self.sample_rate = int(round(float(sample_rate)))
        self.channels = channels
        self.bits = bits
        self.block_align = channels * bits // 8
        self.cap = chunk_frames * self.block_align
        self.nbuf = nbuf
        self.pending = bytearray()
        self.ok = False
        self.error = ""
        self._h = ctypes.c_void_p()
        self._slots: list[dict] = []
        if _mm is None:
            self.error = "winmm 不可用"
            return
        fmt = WAVEFORMATEX(
            nChannels=channels,
            nSamplesPerSec=self.sample_rate,
            nAvgBytesPerSec=self.sample_rate * self.block_align,
            nBlockAlign=self.block_align,
            wBitsPerSample=bits,
            cbSize=0,
        )
        fmt.wFormatTag = _WAVE_FORMAT_PCM
        rc = _mm.waveOutOpen(ctypes.byref(self._h), WAVE_MAPPER, ctypes.byref(fmt), 0, 0, 0)
        if rc != 0:
            self.error = f"waveOutOpen 失败 rc={rc}（无输出设备或被独占）"
            self._h = ctypes.c_void_p()
            return
        for _ in range(nbuf):
            buf = ctypes.create_string_buffer(self.cap)
            hdr = WAVEHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = 0
            hdr.dwFlags = 0
            hdr.dwLoops = 0
            self._slots.append({"buf": buf, "hdr": hdr, "busy": False})
        self.ok = True

    # ------------------------------------------------------------------
    def set_volume(self, volume: float) -> None:
        """0.0 ~ 1.0 线性音量（waveOutSetVolume 的 16 位左右声道各一份）。"""
        if not self.ok:
            return
        v = max(0.0, min(1.0, float(volume)))
        w = int(v * 0xFFFF)
        _mm.waveOutSetVolume(self._h, w | (w << 16))

    def write(self, pcm: bytes) -> None:
        if not pcm or not self.ok:
            return
        self.pending += pcm
        self._pump()

    def _pump(self) -> None:
        while self.ok and len(self.pending) >= self.cap:
            free = self._take_free_slot()
            if free is None:
                break
            data = bytes(self.pending[: self.cap])
            del self.pending[: self.cap]
            ctypes.memmove(free["buf"], data, self.cap)
            hdr = free["hdr"]
            hdr.dwBufferLength = self.cap
            hdr.dwFlags = 0
            hdr.dwLoops = 0
            hdr.dwBytesRecorded = 0
            rc = _mm.waveOutPrepareHeader(self._h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            if rc != 0:
                self.error = f"waveOutPrepareHeader rc={rc}"
                break
            rc = _mm.waveOutWrite(self._h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            if rc != 0:
                _mm.waveOutUnprepareHeader(self._h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
                # 设备被拔/被独占：停掉输出，后面静默降级
                self.error = f"waveOutWrite rc={rc}"
                self._fail()
                break
            free["busy"] = True
        # 声卡停摆时 pending 会一直涨：只保留最近 nbuf 块，丢旧数据保实时
        limit = self.cap * self.nbuf
        if len(self.pending) > limit + self.cap:
            del self.pending[: len(self.pending) - limit]

    def _take_free_slot(self) -> dict | None:
        for s in self._slots:
            if not s["busy"]:
                return s
            if s["hdr"].dwFlags & WHDR_DONE:
                _mm.waveOutUnprepareHeader(self._h, ctypes.byref(s["hdr"]), ctypes.sizeof(WAVEHDR))
                s["busy"] = False
                return s
        return None

    def _fail(self) -> None:
        self.ok = False
        try:
            _mm.waveOutReset(self._h)
        except Exception:
            pass
        for s in self._slots:
            if s["busy"]:
                _mm.waveOutUnprepareHeader(self._h, ctypes.byref(s["hdr"]), ctypes.sizeof(WAVEHDR))
                s["busy"] = False
        try:
            _mm.waveOutClose(self._h)
        except Exception:
            pass
        self._slots.clear()
        self.pending.clear()

    def close(self) -> None:
        if self.ok:
            self.ok = False
            try:
                _mm.waveOutReset(self._h)
            except Exception:
                pass
            for s in self._slots:
                if s["busy"]:
                    _mm.waveOutUnprepareHeader(self._h, ctypes.byref(s["hdr"]), ctypes.sizeof(WAVEHDR))
                    s["busy"] = False
            try:
                _mm.waveOutClose(self._h)
            except Exception:
                pass
        self._slots.clear()
        self.pending.clear()

    def __enter__(self) -> "WaveOutPlayer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()