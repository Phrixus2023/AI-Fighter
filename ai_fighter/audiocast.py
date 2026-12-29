"""把内核 PCM 音频（s16le 立体声）通过本地 TCP 广播出去，给独立进程的录屏 ffmpeg 当音轨。

街机窗口：``python scripts/arcade_kof97_fb.py --audio-port 18770``
录屏：    ``python scripts/record_arcade.py --seconds 20 --audio-port 18770``

没有客户端连接时数据直接丢掉（不占内存、不拖慢主循环）；有客户端时后台线程按连接发送。
"""

from __future__ import annotations

import socket
import threading


class PcmBroadcaster:
    def __init__(self, port: int, host: str = "127.0.0.1", backlog_bytes: int = 48000 * 4 * 2) -> None:
        self.host = host
        self.port = int(port)
        self.backlog = int(backlog_bytes)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, self.port))
        self._sock.listen(4)
        self._sock.setblocking(False)
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._clients: list[socket.socket] = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, name="pcm-broadcast", daemon=True)
        self._t.start()
        self.clients_total = 0

    def push(self, pcm: bytes) -> None:
        if not pcm:
            return
        with self._lock:
            self._buf += pcm
            # 客户端不读时最多攒 backlog 字节，旧数据丢掉，保持实时
            if len(self._buf) > self.backlog:
                del self._buf[: len(self._buf) - self.backlog]

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                while True:
                    c, _ = self._sock.accept()
                    c.settimeout(0.05)
                    self._clients.append(c)
                    self.clients_total += 1
            except (BlockingIOError, OSError):
                pass
            with self._lock:
                data = bytes(self._buf)
                self._buf.clear()
            if data and self._clients:
                for c in list(self._clients):
                    try:
                        c.sendall(data)
                    except Exception:
                        try:
                            c.close()
                        except Exception:
                            pass
                        try:
                            self._clients.remove(c)
                        except ValueError:
                            pass
            self._stop.wait(0.008)

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except Exception:
            pass
        for c in list(self._clients):
            try:
                c.close()
            except Exception:
                pass
        self._clients.clear()
        with self._lock:
            self._buf.clear()
        try:
            self._t.join(timeout=0.5)
        except Exception:
            pass