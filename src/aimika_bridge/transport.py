"""到板子的字节通路：找串口、开关、读写。

Protocol 只依赖这里的 Link 接口，所以同一套协议代码既能走真串口，也能走模拟器里的回环。
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass

from .errors import Aimika_bridgeConnectError, Aimika_bridgeError, Aimika_bridgePortBusy, Aimika_bridgeTimeout

VID = 0x04D8          # Microchip
PID = 0x00DD          # MCP2221A：AI 米卡板载的 USB 转串口
DEFAULT_BAUD = 115200
BAUDS = (9600, 19200, 38400, 57600, 115200, 230400, 460800)


@dataclass
class PortInfo:
    device: str
    vid: int | None = None
    pid: int | None = None
    description: str = ""
    hwid: str = ""

    @property
    def is_aimika_bridge(self) -> bool:
        return self.vid == VID and self.pid == PID

    def describe(self) -> str:
        ids = f"VID:PID={self.vid:04X}:{self.pid:04X}" if self.vid is not None and self.pid is not None else "VID:PID 未知"
        return f"{self.device}  {self.description}  {ids}"


def _darwin_usb_locations(vid: int, pid: int) -> list[str]:
    """macOS 上某些版本 pyserial 拿不到 CDC 串口的 VID/PID，但串口名里带着 USB 位置号
    （/dev/cu.usbmodem14201 ↔ locationID 0x14200000）。用 ioreg 把位置号查出来备查。"""
    try:
        txt = subprocess.run(["ioreg", "-p", "IOUSB", "-l", "-w", "0"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    locs: list[str] = []
    cur_vid = cur_pid = cur_loc = None
    for line in txt.splitlines():
        s = line.strip()
        if s.startswith("+-o "):
            cur_vid = cur_pid = cur_loc = None
        elif s.startswith('"idVendor"'):
            cur_vid = int(s.rsplit("=", 1)[1])
        elif s.startswith('"idProduct"'):
            cur_pid = int(s.rsplit("=", 1)[1])
        elif s.startswith('"locationID"'):
            cur_loc = int(s.rsplit("=", 1)[1])
            if cur_vid == vid and cur_pid == pid:
                locs.append(format(cur_loc, "08x").rstrip("0"))
    return locs


def discover_ports() -> list[PortInfo]:
    """列出串口，AI 米卡排在最前。不打开任何串口。"""
    try:
        from serial.tools import list_ports
    except ImportError as e:                                # 没装 pyserial
        raise Aimika_bridgeError("找不到 pyserial，请先 pip install pyserial") from e
    out = []
    for p in list_ports.comports(include_links=False):
        out.append(PortInfo(p.device, p.vid, p.pid, p.description or "", p.hwid or ""))
    if sys.platform == "darwin" and not any(q.is_aimika_bridge for q in out):
        locs = _darwin_usb_locations(VID, PID)
        if locs:
            for q in out:
                if q.vid is None and "usbmodem" in q.device.lower():
                    digits = q.device.lower().split("usbmodem", 1)[1]
                    if any(digits.startswith(loc) for loc in locs):
                        q.vid, q.pid = VID, PID
                        q.hwid = (q.hwid + " (按 ioreg 位置号匹配)").strip()
    out.sort(key=lambda q: (not q.is_aimika_bridge, "bluetooth" in q.device.lower(), q.device))
    return out


def find_aimika_bridge_port() -> str | None:
    cands = [q for q in discover_ports() if q.is_aimika_bridge]
    return cands[0].device if len(cands) == 1 else None


class Link:
    """一条到固件的字节通路。子类要实现下面这些方法。"""

    is_open = False

    def open(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def read_line(self, timeout: float) -> bytes | None:
        """读到一行（含结尾的 \\n）就返回；超时返回 None。"""
        raise NotImplementedError

    def read(self, n: int, timeout: float) -> bytes:
        """最多读 n 个字节，超时时返回已读到的部分。"""
        raise NotImplementedError

    def reset_input(self) -> None:
        raise NotImplementedError

    def set_baud(self, baud: int) -> None:
        raise NotImplementedError

    @property
    def baud(self) -> int:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


class SerialLink(Link):
    """真串口。exclusive=True：同一时刻只允许一个进程占用。"""

    def __init__(self, port: str, baud: int = DEFAULT_BAUD):
        self.port = port
        self._baud = baud
        self._s = None
        self.is_open = False

    def open(self) -> None:
        import serial
        try:
            self._s = serial.Serial(self.port, self._baud, timeout=1.0, write_timeout=30.0, exclusive=True)
        except serial.SerialException as e:
            msg = str(e).lower()
            # 别的进程正开着这个口时，三种系统的说法：Linux "Device or resource busy"、Windows "Access denied"；
            # macOS 独占打开时是 "Could not exclusively lock port"（Errno 35）
            if "busy" in msg or "exclusively lock" in msg or "exclusive use" in msg or "errno 16" in msg or "access is denied" in msg:
                raise Aimika_bridgePortBusy(f"串口 {self.port} 正被别的程序占用（长稳之类的测试脚本、MPLAB 的串口窗口、"
                                   f"串口助手、另一个 aimika_bridge 程序都会占用）") from e
            raise Aimika_bridgeConnectError(f"打不开串口 {self.port}：{e}") from e
        self.is_open = True
        self.reset_input()

    def close(self) -> None:
        if self._s is not None:
            try:
                self._s.close()
            finally:
                self._s = None
                self.is_open = False

    def write(self, data: bytes) -> None:
        import serial
        if self._s is None:
            raise Aimika_bridgeConnectError("串口没有打开")
        try:
            self._s.write(data)
        except serial.SerialTimeoutException as e:
            raise Aimika_bridgeTimeout(f"向 {self.port} 写数据超时") from e
        except serial.SerialException as e:
            raise Aimika_bridgeError(f"串口写出错：{e}") from e

    def read_line(self, timeout: float) -> bytes | None:
        import serial
        if self._s is None:
            raise Aimika_bridgeConnectError("串口没有打开")
        try:
            self._s.timeout = timeout
            line = self._s.read_until(b"\n", size=4096)
        except serial.SerialException as e:
            raise Aimika_bridgeError(f"串口读出错：{e}") from e
        return line if line.endswith(b"\n") else None

    def read(self, n: int, timeout: float) -> bytes:
        import serial
        if self._s is None:
            raise Aimika_bridgeConnectError("串口没有打开")
        try:
            self._s.timeout = timeout
            return bytes(self._s.read(n))
        except serial.SerialException as e:
            raise Aimika_bridgeError(f"串口读出错：{e}") from e

    def reset_input(self) -> None:
        if self._s is not None:
            self._s.reset_input_buffer()

    def set_baud(self, baud: int) -> None:
        if self._s is not None and self._baud != baud:
            self._s.baudrate = baud
        self._baud = baud

    @property
    def baud(self) -> int:
        return self._baud

    def describe(self) -> str:
        return f"{self.port} @ {self._baud}"
