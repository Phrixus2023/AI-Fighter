"""AI-Fighter：无头 libretro 前端。

用 ctypes 直接加载 libretro 内核（如 fbneo_libretro.dll），不依赖 RetroArch：

* 逐帧步进 ``run_frame()``，每帧前设置 1P/2P 按键掩码；
* 视频回调拿到原始帧，可转成 RGB numpy 数组或直接存 PNG；
* ``save_state()`` / ``load_state()`` 做即时存档、悔棋、搜索；
* ``read_memory(RETRO_MEMORY_SYSTEM_RAM)`` 直接读游戏 RAM（拳皇 97/98 为 68K 工作内存）；
* 不按真实时间节拍跑，可以全速（通常几百到上千帧/秒）用于训练。

只实现了 libretro 的一小部分环境命令，够 FBNeo 和 2048 这类内核跑起来。
"""

from __future__ import annotations

import ctypes as C
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# --------------------------------------------------------------------------
# libretro 常量
# --------------------------------------------------------------------------
RETRO_API_VERSION = 1

# 环境命令（retro_environment_t 的 cmd 参数）。数值与 libretro.h 逐一核对过：
# 它们不是连续编号，而且很多命令带 EXPERIMENTAL 位（0x10000），写错会误改内核传进来的指针。
_EXP = 0x10000
ENV_SET_ROTATION = 1
ENV_GET_OVERSCAN = 2
ENV_GET_CAN_DUPE = 3
ENV_SET_MESSAGE = 6
ENV_SHUTDOWN = 7
ENV_SET_PERFORMANCE_LEVEL = 8
ENV_GET_SYSTEM_DIRECTORY = 9
ENV_SET_PIXEL_FORMAT = 10
ENV_SET_INPUT_DESCRIPTORS = 11
ENV_SET_KEYBOARD_CALLBACK = 12
ENV_SET_DISK_CONTROL_INTERFACE = 13
ENV_SET_HW_RENDER = 14
ENV_GET_VARIABLE = 15
ENV_SET_VARIABLES = 16
ENV_GET_VARIABLE_UPDATE = 17
ENV_SET_SUPPORT_NO_GAME = 18
ENV_GET_LIBRETRO_PATH = 19
ENV_SET_FRAME_TIME_CALLBACK = 21
ENV_SET_AUDIO_CALLBACK = 22
ENV_GET_RUMBLE_INTERFACE = 23
ENV_GET_INPUT_DEVICE_CAPABILITIES = 24
ENV_GET_LOG_INTERFACE = 27
ENV_GET_PERF_INTERFACE = 28
ENV_GET_LOCATION_INTERFACE = 29
ENV_GET_CORE_ASSETS_DIRECTORY = 30
ENV_GET_SAVE_DIRECTORY = 31
ENV_SET_SYSTEM_AV_INFO = 32
ENV_SET_PROC_ADDRESS_CALLBACK = 33
ENV_SET_SUBSYSTEM_INFO = 34
ENV_SET_CONTROLLER_INFO = 35
ENV_SET_MEMORY_MAPS = 36 | _EXP
ENV_SET_GEOMETRY = 37
ENV_GET_USERNAME = 38
ENV_GET_LANGUAGE = 39
ENV_SET_SUPPORT_ACHIEVEMENTS = 42 | _EXP
ENV_SET_SERIALIZATION_QUIRKS = 44
ENV_GET_VFS_INTERFACE = 45 | _EXP
ENV_GET_LED_INTERFACE = 46 | _EXP
ENV_GET_AUDIO_VIDEO_ENABLE = 47 | _EXP
ENV_GET_MIDI_INTERFACE = 48 | _EXP
ENV_GET_FASTFORWARDING = 49 | _EXP
ENV_GET_TARGET_REFRESH_RATE = 50 | _EXP
ENV_GET_INPUT_BITMASKS = 51 | _EXP
ENV_GET_CORE_OPTIONS_VERSION = 52
ENV_SET_CORE_OPTIONS = 53
ENV_SET_CORE_OPTIONS_INTL = 54
ENV_SET_CORE_OPTIONS_DISPLAY = 55
ENV_GET_PREFERRED_HW_RENDER = 56
ENV_GET_MESSAGE_INTERFACE_VERSION = 59
ENV_SET_MESSAGE_EXT = 60
ENV_GET_INPUT_MAX_USERS = 61
ENV_SET_CORE_OPTIONS_V2 = 67
ENV_SET_CORE_OPTIONS_V2_INTL = 68
ENV_SET_CORE_OPTIONS_UPDATE_DISPLAY_CALLBACK = 69
ENV_GET_SAVESTATE_CONTEXT = 72 | _EXP

# 像素格式（SET_PIXEL_FORMAT）
PIXEL_FORMAT_0RGB1555 = 0
PIXEL_FORMAT_XRGB8888 = 1
PIXEL_FORMAT_RGB565 = 2

# 设备
DEVICE_NONE = 0
DEVICE_JOYPAD = 1
DEVICE_ANALOG = 5

# RetroPad 按键 id（也用作按键掩码的位序号）
JOYPAD_B = 0
JOYPAD_Y = 1
JOYPAD_SELECT = 2
JOYPAD_START = 3
JOYPAD_UP = 4
JOYPAD_DOWN = 5
JOYPAD_LEFT = 6
JOYPAD_RIGHT = 7
JOYPAD_A = 8
JOYPAD_X = 9
JOYPAD_L = 10
JOYPAD_R = 11
JOYPAD_L2 = 12
JOYPAD_R2 = 13
JOYPAD_L3 = 14
JOYPAD_R3 = 15
JOYPAD_MASK_ID = 256  # 位掩码查询用的特殊 id

# 内存类型
MEMORY_SAVE_RAM = 0
MEMORY_RTC = 1
MEMORY_SYSTEM_RAM = 2
MEMORY_VIDEO_RAM = 3


# --------------------------------------------------------------------------
# 结构体
# --------------------------------------------------------------------------
class retro_system_info(C.Structure):
    _fields_ = [
        ("library_name", C.c_char_p),
        ("library_version", C.c_char_p),
        ("valid_extensions", C.c_char_p),
        ("need_fullpath", C.c_bool),
        ("block_extract", C.c_bool),
    ]


class retro_game_geometry(C.Structure):
    _fields_ = [
        ("base_width", C.c_uint),
        ("base_height", C.c_uint),
        ("max_width", C.c_uint),
        ("max_height", C.c_uint),
        ("aspect_ratio", C.c_float),
    ]


class retro_system_timing(C.Structure):
    _fields_ = [
        ("fps", C.c_double),
        ("sample_rate", C.c_double),
    ]


class retro_system_av_info(C.Structure):
    _fields_ = [
        ("geometry", retro_game_geometry),
        ("timing", retro_system_timing),
    ]


class retro_game_info(C.Structure):
    _fields_ = [
        ("path", C.c_char_p),
        ("data", C.c_void_p),
        ("size", C.c_size_t),
        ("meta", C.c_char_p),
    ]


class retro_variable(C.Structure):
    _fields_ = [
        ("key", C.c_char_p),
        ("value", C.c_char_p),
    ]


class retro_memory_descriptor(C.Structure):
    _fields_ = [
        ("flags", C.c_uint64),
        ("ptr", C.c_void_p),
        ("offset", C.c_size_t),
        ("start", C.c_size_t),
        ("select", C.c_size_t),
        ("disconnect", C.c_size_t),
        ("len", C.c_size_t),
        ("addrspace", C.c_char_p),
    ]


class retro_memory_map(C.Structure):
    _fields_ = [
        ("descriptors", C.POINTER(retro_memory_descriptor)),
        ("num_descriptors", C.c_uint),
    ]


ENV_CB = C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
VIDEO_CB = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)
AUDIO_SAMPLE_CB = C.CFUNCTYPE(None, C.c_int16, C.c_int16)
AUDIO_BATCH_CB = C.CFUNCTYPE(C.c_size_t, C.POINTER(C.c_int16), C.c_size_t)
INPUT_POLL_CB = C.CFUNCTYPE(None)
INPUT_STATE_CB = C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint)


def _decode(p: bytes | None) -> str:
    if not p:
        return ""
    try:
        return p.decode("utf-8")
    except UnicodeDecodeError:
        return p.decode("latin-1", errors="replace")


@dataclass
class Frame:
    """一帧原始画面（未转 RGB）。"""

    width: int
    height: int
    pitch: int
    fmt: int
    raw: bytes

    def to_rgb(self):
        """转成 (H, W, 3) uint8 RGB 数组。"""
        import numpy as np

        w, h, bpp = self.width, self.height, self.bpp
        buf = np.frombuffer(self.raw, dtype=np.uint8).reshape(h, self.pitch)
        row = np.ascontiguousarray(buf[:, : w * bpp])
        if self.fmt == PIXEL_FORMAT_RGB565:
            v = row.view("<u2").reshape(h, w).astype(np.uint32)
            r = ((v >> 11) & 0x1F).astype(np.uint8)
            g = ((v >> 5) & 0x3F).astype(np.uint8)
            b = (v & 0x1F).astype(np.uint8)
            rgb = np.empty((h, w, 3), dtype=np.uint8)
            rgb[..., 0] = (r << 3) | (r >> 2)
            rgb[..., 1] = (g << 2) | (g >> 4)
            rgb[..., 2] = (b << 3) | (b >> 2)
            return rgb
        if self.fmt == PIXEL_FORMAT_XRGB8888:
            v = row.view("<u4").reshape(h, w)
            rgb = np.empty((h, w, 3), dtype=np.uint8)
            rgb[..., 0] = ((v >> 16) & 0xFF).astype(np.uint8)
            rgb[..., 1] = ((v >> 8) & 0xFF).astype(np.uint8)
            rgb[..., 2] = (v & 0xFF).astype(np.uint8)
            return rgb
        # 0RGB1555
        v = row.view("<u2").reshape(h, w).astype(np.uint32)
        r = ((v >> 10) & 0x1F).astype(np.uint8)
        g = ((v >> 5) & 0x1F).astype(np.uint8)
        b = (v & 0x1F).astype(np.uint8)
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        rgb[..., 0] = (r << 3) | (r >> 2)
        rgb[..., 1] = (g << 3) | (g >> 2)
        rgb[..., 2] = (b << 3) | (b >> 2)
        return rgb

    @property
    def bpp(self) -> int:
        return 4 if self.fmt == PIXEL_FORMAT_XRGB8888 else 2

    def save_png(self, path: str | os.PathLike) -> None:
        from PIL import Image

        Image.fromarray(self.to_rgb(), "RGB").save(path)


@dataclass
class MemoryBlock:
    """核心通过 SET_MEMORY_MAPS 报告的地址区段。"""

    name: str
    ptr: int
    start: int
    length: int
    flags: int


class LibretroCoreError(RuntimeError):
    pass


class LibretroCore:
    """一个 libretro 内核实例（单线程使用）。"""

    def __init__(
        self,
        core_path: str | os.PathLike,
        system_dir: str | os.PathLike | None = None,
        save_dir: str | os.PathLike | None = None,
        options: dict[str, str] | None = None,
        title: str = "AI-Fighter",
        log: Callable[[str], None] | None = None,
    ):
        self.core_path = str(Path(core_path).resolve())
        self.system_dir = str(Path(system_dir or Path(self.core_path).parent).resolve())
        self.save_dir = str(Path(save_dir or self.system_dir).resolve())
        self.options = dict(options or {})
        self.core_defaults: dict[str, str] = {}
        self.pixel_format = PIXEL_FORMAT_0RGB1555
        self.frame: Frame | None = None
        self.av_info = retro_system_av_info()
        self.memory_blocks: list[MemoryBlock] = []
        self.pads = [0, 0]  # 两个端口的按键位掩码
        self.frames_run = 0
        self._log = log
        self._value_refs: dict[str, bytes] = {}
        self._dir_bytes: dict[str, bytes] = {}
        self._loaded = False
        self._initialized = False
        self._keep_refs: list = []
        self._messages: list[str] = []
        self._audio_bytes = 0
        # 音频采集：默认关（只计数，不拷贝，最快）；需要声音/录音时置 collect_audio=True，
        # 每帧后 core.take_audio() 取走 s16le 立体声 PCM（采样率 core.av_info.timing.sample_rate）
        self.collect_audio = False
        self._audio_buf = bytearray()
        self.audio_dropped = 0

        if not os.path.isfile(self.core_path):
            raise LibretroCoreError(f"找不到内核文件: {self.core_path}")

        try:
            os.add_dll_directory(os.path.dirname(self.core_path))
        except (AttributeError, OSError):
            pass
        self._lib = C.CDLL(self.core_path)
        self._bind()

        # 回调必须保持引用，否则会被 GC 回收导致崩溃
        self._env_cb = ENV_CB(self._on_env)
        self._video_cb = VIDEO_CB(self._on_video)
        self._audio_sample_cb = AUDIO_SAMPLE_CB(self._on_audio_sample)
        self._audio_batch_cb = AUDIO_BATCH_CB(self._on_audio_batch)
        self._input_poll_cb = INPUT_POLL_CB(self._on_input_poll)
        self._input_state_cb = INPUT_STATE_CB(self._on_input_state)
        self._keep_refs.extend(
            [self._env_cb, self._video_cb, self._audio_sample_cb, self._audio_batch_cb,
             self._input_poll_cb, self._input_state_cb]
        )

        self._lib.retro_set_environment(self._env_cb)
        self._lib.retro_set_video_refresh(self._video_cb)
        self._lib.retro_set_audio_sample(self._audio_sample_cb)
        self._lib.retro_set_audio_sample_batch(self._audio_batch_cb)
        self._lib.retro_set_input_poll(self._input_poll_cb)
        self._lib.retro_set_input_state(self._input_state_cb)

        api = self._lib.retro_api_version()
        if api != RETRO_API_VERSION:
            raise LibretroCoreError(f"不支持的 libretro API 版本: {api}")

        self._lib.retro_init()
        self._initialized = True

    # ------------------------------------------------------------------ 绑定
    def _bind(self) -> None:
        lib = self._lib
        lib.retro_api_version.restype = C.c_uint
        lib.retro_set_environment.argtypes = [ENV_CB]
        lib.retro_set_video_refresh.argtypes = [VIDEO_CB]
        lib.retro_set_audio_sample.argtypes = [AUDIO_SAMPLE_CB]
        lib.retro_set_audio_sample_batch.argtypes = [AUDIO_BATCH_CB]
        lib.retro_set_input_poll.argtypes = [INPUT_POLL_CB]
        lib.retro_set_input_state.argtypes = [INPUT_STATE_CB]
        lib.retro_init.argtypes = []
        lib.retro_deinit.argtypes = []
        lib.retro_get_system_info.argtypes = [C.POINTER(retro_system_info)]
        lib.retro_get_system_av_info.argtypes = [C.POINTER(retro_system_av_info)]
        lib.retro_load_game.argtypes = [C.POINTER(retro_game_info)]
        lib.retro_load_game.restype = C.c_bool
        lib.retro_unload_game.argtypes = []
        lib.retro_run.argtypes = []
        lib.retro_reset.argtypes = []
        lib.retro_serialize_size.restype = C.c_size_t
        lib.retro_serialize.argtypes = [C.c_void_p, C.c_size_t]
        lib.retro_serialize.restype = C.c_bool
        lib.retro_unserialize.argtypes = [C.c_void_p, C.c_size_t]
        lib.retro_unserialize.restype = C.c_bool
        lib.retro_get_memory_data.argtypes = [C.c_uint]
        lib.retro_get_memory_data.restype = C.c_void_p
        lib.retro_get_memory_size.argtypes = [C.c_uint]
        lib.retro_get_memory_size.restype = C.c_size_t
        for name in ("retro_set_controller_port_device",):
            if hasattr(lib, name):
                getattr(lib, name).argtypes = [C.c_uint, C.c_uint]
        if hasattr(lib, "retro_get_region"):
            lib.retro_get_region.restype = C.c_uint

    # ------------------------------------------------------------- 环境回调
    def _on_env(self, cmd: int, data: int) -> bool:
        try:
            return self._handle_env(cmd, data)
        except Exception as exc:  # 绝不能让异常穿过 ctypes 回调
            self._log_msg(f"[env] cmd={cmd} 处理出错: {exc!r}")
            return False

    def _handle_env(self, cmd: int, data: int) -> bool:
        if cmd == ENV_GET_OVERSCAN:
            if data:
                C.cast(data, C.POINTER(C.c_bool))[0] = True
            return True
        if cmd == ENV_GET_CAN_DUPE:
            if data:
                C.cast(data, C.POINTER(C.c_bool))[0] = True
            return True
        if cmd == ENV_SET_PIXEL_FORMAT:
            if data:
                self.pixel_format = int(C.cast(data, C.POINTER(C.c_int))[0])
            return True
        if cmd == ENV_GET_SYSTEM_DIRECTORY:
            return self._write_cstr(data, "system", self.system_dir)
        if cmd == ENV_GET_SAVE_DIRECTORY:
            return self._write_cstr(data, "save", self.save_dir)
        if cmd == ENV_GET_CORE_ASSETS_DIRECTORY:
            return self._write_cstr(data, "assets", self.system_dir)
        if cmd == ENV_GET_LIBRETRO_PATH:
            return self._write_cstr(data, "libretro", self.core_path)
        if cmd == ENV_GET_VARIABLE:
            if not data:
                return False
            var = C.cast(data, C.POINTER(retro_variable)).contents
            key = _decode(var.key)
            value = self.options.get(key)
            if value is None:
                var.value = None
                return False
            raw = str(value).encode("utf-8")
            self._value_refs[key] = raw
            var.value = raw
            return True
        if cmd == ENV_SET_VARIABLES:
            if data:
                arr = C.cast(data, C.POINTER(retro_variable))
                i = 0
                while arr[i].key:
                    self.core_defaults[_decode(arr[i].key)] = _decode(arr[i].value)
                    i += 1
            return True
        if cmd == ENV_GET_VARIABLE_UPDATE:
            if data:
                C.cast(data, C.POINTER(C.c_bool))[0] = False
            return True
        if cmd == ENV_GET_INPUT_BITMASKS:
            # 告诉内核：前端不走位掩码查询，逐键轮询（更兼容）
            if data:
                C.cast(data, C.POINTER(C.c_bool))[0] = False
            return True
        if cmd == ENV_GET_CORE_OPTIONS_VERSION:
            # 声明只支持 legacy 选项接口（GET_VARIABLE / SET_VARIABLES）
            if data:
                C.cast(data, C.POINTER(C.c_uint))[0] = 0
            return True
        if cmd == ENV_SET_GEOMETRY:
            if data:
                geo = C.cast(data, C.POINTER(retro_game_geometry)).contents
                self.av_info.geometry = geo
            return True
        if cmd == ENV_SET_SYSTEM_AV_INFO:
            if data:
                self.av_info = C.cast(data, C.POINTER(retro_system_av_info)).contents
            return True
        if cmd == ENV_SET_MEMORY_MAPS:
            if data:
                mm = C.cast(data, C.POINTER(retro_memory_map)).contents
                blocks = []
                for i in range(mm.num_descriptors):
                    d = mm.descriptors[i]
                    blocks.append(MemoryBlock(
                        name=_decode(d.addrspace) or f"block{i}",
                        ptr=d.ptr or 0,
                        start=d.start,
                        length=d.len,
                        flags=d.flags,
                    ))
                self.memory_blocks = blocks
            return True
        if cmd in (ENV_SET_INPUT_DESCRIPTORS, ENV_SET_CONTROLLER_INFO, ENV_SET_PERFORMANCE_LEVEL,
                   ENV_SET_SUPPORT_NO_GAME, ENV_SET_SUPPORT_ACHIEVEMENTS, ENV_SET_SERIALIZATION_QUIRKS,
                   ENV_SET_CORE_OPTIONS_DISPLAY, ENV_SET_ROTATION):
            return True
        if cmd == ENV_GET_LANGUAGE:
            if data:
                C.cast(data, C.POINTER(C.c_uint))[0] = 0
            return True
        if cmd == ENV_GET_AUDIO_VIDEO_ENABLE:
            if data:
                C.cast(data, C.POINTER(C.c_int))[0] = 3  # 视频 + 音频
            return True
        if cmd == ENV_GET_FASTFORWARDING:
            if data:
                C.cast(data, C.POINTER(C.c_bool))[0] = False
            return True
        if cmd == ENV_GET_INPUT_MAX_USERS:
            if data:
                C.cast(data, C.POINTER(C.c_uint))[0] = 2
            return True
        if cmd == ENV_GET_MESSAGE_INTERFACE_VERSION:
            if data:
                C.cast(data, C.POINTER(C.c_uint))[0] = 1
            return True
        if cmd == ENV_SET_MESSAGE:
            if data:
                # struct retro_message { const char *msg; unsigned frames; }
                self._messages.append(_decode(C.cast(data, C.POINTER(C.c_char_p))[0]))
            return True
        if cmd == ENV_SET_MESSAGE_EXT:
            if data:
                # struct retro_message_ext 的第一个字段是 const char *msg
                self._messages.append(_decode(C.cast(data, C.POINTER(C.c_char_p))[0]))
            return True
        if cmd == ENV_GET_SAVESTATE_CONTEXT:
            if data:
                C.cast(data, C.POINTER(C.c_uint))[0] = 0
            return True
        # 其余命令（硬件渲染、VFS、日志接口、核心新选项接口等）一律不支持
        return False

    def _write_cstr(self, data: int, key: str, value: str) -> bool:
        if not data:
            return False
        raw = os.fsencode(value)
        self._dir_bytes[key] = raw
        C.cast(data, C.POINTER(C.c_char_p))[0] = raw
        return True

    def _log_msg(self, text: str) -> None:
        if self._log:
            self._log(text)

    # ------------------------------------------------------------- 媒体回调
    def _on_video(self, data: int, width: int, height: int, pitch: int) -> None:
        if not data:
            return  # 重复帧：沿用上一帧
        raw = C.string_at(data, pitch * height)
        self.frame = Frame(width=width, height=height, pitch=pitch, fmt=self.pixel_format, raw=raw)

    def _on_audio_sample(self, left: int, right: int) -> None:
        self._audio_bytes += 4
        if self.collect_audio:
            self._audio_buf += struct.pack("<hh", int(left), int(right))

    def _on_audio_batch(self, data, frames: int) -> int:
        n = frames * 4
        self._audio_bytes += n
        if self.collect_audio and data and n > 0:
            self._audio_buf += C.string_at(data, n)
        return frames

    def take_audio(self) -> bytes:
        """取走自上次调用以来采集到的 PCM（s16le 交织立体声）；未开 collect_audio 时返回 b""。"""
        if not self._audio_buf:
            return b""
        out = bytes(self._audio_buf)
        self._audio_buf.clear()
        return out

    def discard_audio(self) -> int:
        n = len(self._audio_buf)
        self._audio_buf.clear()
        return n

    @property
    def sample_rate(self) -> float:
        return float(self.av_info.timing.sample_rate)

    def _on_input_poll(self) -> None:
        pass

    def _on_input_state(self, port: int, device: int, index: int, btn: int) -> int:
        if device == DEVICE_JOYPAD and index == 0:
            if btn == JOYPAD_MASK_ID:
                return self.pads[port] if port < len(self.pads) else 0
            if btn <= 15 and port < len(self.pads):
                return 1 if (self.pads[port] >> btn) & 1 else 0
        return 0

    # --------------------------------------------------------------- 对外 API
    def system_info(self) -> retro_system_info:
        info = retro_system_info()
        self._lib.retro_get_system_info(C.byref(info))
        return info

    def load(self, content_path: str | os.PathLike | None = None) -> None:
        """加载游戏内容（ROM / 光盘镜像）。content_path 为 None 时尝试无内容加载。"""
        info = retro_game_info()
        data_buf = None
        if content_path is not None:
            p = Path(content_path)
            if not p.is_file():
                raise LibretroCoreError(f"找不到游戏文件: {p}")
            sinfo = self.system_info()
            path_b = os.fsencode(str(p.resolve()))
            self._keep_refs.append(path_b)
            if sinfo.need_fullpath:
                info.path = path_b
            else:
                data_buf = p.read_bytes()
                self._keep_refs.append(data_buf)
                info.path = path_b
                info.data = C.cast(C.c_char_p(data_buf), C.c_void_p)
                info.size = len(data_buf)
        ok = self._lib.retro_load_game(C.byref(info) if content_path is not None else None)
        if not ok:
            raise LibretroCoreError(f"内核拒绝加载游戏: {content_path}")
        self._loaded = True
        self._lib.retro_get_system_av_info(C.byref(self.av_info))

    def run_frame(self) -> Frame | None:
        """推进一帧（约 1/59.6 秒）。返回最新一帧原始画面。"""
        self._lib.retro_run()
        self.frames_run += 1
        return self.frame

    def reset(self) -> None:
        self._lib.retro_reset()

    def set_pad(self, port: int, mask: int) -> None:
        self.pads[port] = mask & 0xFFFF

    def set_pads(self, p1: int, p2: int = 0) -> None:
        self.pads[0] = p1 & 0xFFFF
        self.pads[1] = p2 & 0xFFFF

    def save_state(self) -> bytes:
        size = self._lib.retro_serialize_size()
        if size == 0:
            raise LibretroCoreError("该内核不支持即时存档")
        buf = C.create_string_buffer(size)
        if not self._lib.retro_serialize(buf, size):
            raise LibretroCoreError("保存即时存档失败")
        return buf.raw

    def load_state(self, state: bytes) -> None:
        buf = C.create_string_buffer(state, len(state))
        if not self._lib.retro_unserialize(buf, len(state)):
            raise LibretroCoreError("读取即时存档失败")

    # ---------------------------------------------------------------- 内存
    def memory(self, mem_id: int = MEMORY_SYSTEM_RAM) -> tuple[int, int]:
        """返回 (内存块首地址, 字节数)；没有则 (0, 0)。"""
        ptr = self._lib.retro_get_memory_data(mem_id) or 0
        size = int(self._lib.retro_get_memory_size(mem_id) or 0)
        return int(ptr), size

    def read_memory(self, mem_id: int = MEMORY_SYSTEM_RAM) -> bytes:
        """读出整块内存的副本。"""
        ptr, size = self.memory(mem_id)
        if not ptr or not size:
            return b""
        return C.string_at(ptr, size)

    def read_memory_at(self, offset: int, length: int, mem_id: int = MEMORY_SYSTEM_RAM) -> bytes:
        ptr, size = self.memory(mem_id)
        if not ptr or offset < 0 or offset + length > size:
            raise LibretroCoreError(f"内存越界: offset={offset:#x} length={length} size={size:#x}")
        return C.string_at(ptr + offset, length)

    def block_by_name(self, name: str) -> MemoryBlock | None:
        for b in self.memory_blocks:
            if b.name == name:
                return b
        return None

    # ---------------------------------------------------------------- 生命周期
    def close(self) -> None:
        if self._initialized:
            try:
                if self._loaded:
                    self._lib.retro_unload_game()
            finally:
                self._lib.retro_deinit()
                self._initialized = False
                self._loaded = False

    def __enter__(self) -> "LibretroCore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()