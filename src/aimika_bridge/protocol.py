"""aimika_bridge 行协议：一行命令、一行应答。

命令行里带 `*<n>` 时，换行后面跟 n 个原始字节（载荷），固件收满后回 OK。
固件平时不主动说话（除非开了 HB 心跳），所以严格一问一答。
"""

from __future__ import annotations

import random
import re
import threading
import time

from .errors import Aimika_bridgeCommandError, Aimika_bridgeProtocolError, Aimika_bridgeTimeout
from .transport import Link

MAX_LINE = 95                      # 固件的行缓冲上限
_ERR = re.compile(r"ERR (\d+)(?: (.*))?")
_NO_RETRY = {"BAUD", "RESET", "TONE", "MOTOR", "IRSTART"}   # 重发会改变状态的命令不自动重试


class Protocol:
    def __init__(self, link: Link, timeout: float = 1.0):
        self.link = link
        self.timeout = timeout
        self.stats = {"commands": 0, "timeouts": 0, "retries": 0, "stale": 0}
        self._lock = threading.RLock()
        self._synced = False

    # ------------------------------------------------------------------ 底层
    def _read_response(self, deadline: float) -> str | None:
        """读到下一条 OK/ERR 为止。空行、心跳（HB）和来路不明的行都跳过。"""
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            raw = self.link.read_line(left)
            if raw is None:
                return None
            line = raw.decode("ascii", "replace").strip()
            if not line or line.startswith("HB "):
                continue
            if not (line == "OK" or line.startswith("OK ") or _ERR.match(line)):
                self.stats["stale"] += 1        # 不是应答的行：残片、别的东西、看不懂的
                continue
            return line

    def sync(self, timeout: float | None = None, attempts: int = 2) -> None:
        """和固件对齐：先发一个换行冲掉它行缓冲里的残行，再用随机口令做一次 ECHO。

        期间收到的其他应答（上一条命令迟到的回复、固件出错重同步后补发的错误）一律丢弃。
        第一次对不上就等 0.6 秒再试：固件可能正卡在一段没传完的载荷里，它的载荷超时是 500ms。"""
        limit = timeout or self.timeout
        with self._lock:
            for attempt in range(attempts):
                if attempt:
                    time.sleep(0.6)
                nonce = format(random.getrandbits(32), "08x")
                self.link.reset_input()
                self.link.write(f"\nECHO {nonce}\n".encode("ascii"))
                deadline = time.monotonic() + limit
                while True:
                    resp = self._read_response(deadline)
                    if resp is None:
                        break
                    # 固件在波特率切换后可能补发一条 "ERR 7 rx fault"，属于残留应答。
                    # 它不是本次 ECHO 的应答，跳过继续读，别把它当成一次失败尝试。
                    if resp == "ERR 7 rx fault" or resp.startswith("ERR 7 "):
                        continue
                    if resp == "OK " + nonce:
                        self._synced = True
                        return
            self._synced = False
            raise Aimika_bridgeTimeout("板子没有应答（ECHO 口令对不上）")

    def invalidate(self) -> None:
        """波特率切换、复位之后调用：下一条命令前先重新对齐。"""
        self._synced = False

    def _parse(self, resp: str, line: str) -> str:
        if resp.startswith("OK"):
            self.stats["commands"] += 1
            return resp[3:] if resp[2:3] == " " else resp[2:]
        m = _ERR.match(resp)
        if m:
            raise Aimika_bridgeCommandError(int(m.group(1)), (m.group(2) or "").strip(), line)
        raise Aimika_bridgeProtocolError(f"看不懂的应答：{resp!r}（命令 {line!r}）")

    # ------------------------------------------------------------------ 对外
    def command(self, line: str, payload: bytes | None = None, *, timeout: float | None = None,
                retries: int | None = None) -> str:
        """发一条命令，返回 OK 后面的内容。固件回 ERR 抛 Aimika_bridgeCommandError，
        超时抛 Aimika_bridgeTimeout（先试着重新对齐并对齐上了才重发一次）。"""
        line = line.strip(" \t")               # 只去首尾空白：换行必须留着被下面的检查拦住
        if not line or "\n" in line or "\r" in line or len(line) > MAX_LINE:
            raise ValueError(f"命令行不合法（不能为空、不能有换行、不超过 {MAX_LINE} 个字符）：{line!r}")
        data = line.encode("ascii") + b"\n" + (payload or b"")
        if retries is None:
            retries = 0 if line.split(" ", 1)[0].upper() in _NO_RETRY else 1
        limit = timeout or self.timeout
        with self._lock:
            if not self._synced:
                self.sync(limit)
            resp = None
            for attempt in range(retries + 1):
                deadline = time.monotonic() + limit
                self.link.reset_input()
                self.link.write(data)
                resp = self._read_response(deadline)
                if resp is not None:
                    break
                self.stats["timeouts"] += 1
                self._synced = False
                if attempt >= retries:
                    break
                self.stats["retries"] += 1
                self.sync(limit)                    # 对不上就在这里抛 Aimika_bridgeTimeout
            if resp is None:
                try:
                    self.sync(limit)
                except Aimika_bridgeTimeout:
                    raise Aimika_bridgeTimeout(f"板子不应答（{line!r} 之后连 ECHO 口令也对不上）") from None
                raise Aimika_bridgeTimeout(f"板子没有在 {limit:g} 秒内应答 {line!r}")
            return self._parse(resp, line)

    def binary(self, line: str, n: int, *, timeout: float | None = None) -> bytes:
        """发一条以原始字节（不带换行）作答的命令，收满 n 个字节。"""
        with self._lock:
            if not self._synced:
                self.sync()
            deadline = time.monotonic() + (timeout or self.timeout)
            self.link.reset_input()
            self.link.write((line + "\n").encode("ascii"))
            data = self.link.read(n, max(deadline - time.monotonic(), 0.0))
            if len(data) < n:
                self._synced = False
                raise Aimika_bridgeTimeout(f"{line!r} 只收到 {len(data)}/{n} 个字节")
            self.stats["commands"] += 1
            return data
