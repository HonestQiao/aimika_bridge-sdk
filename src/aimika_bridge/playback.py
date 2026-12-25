"""OLED 高速帧播放：一条独立的裸串口通道，专用于动画逐帧推送。

与 Aimika_bridge 的接口/协议层完全隔离——这里不建连接，只按固件协议直接发
OLEDFRAME。逐帧推送是单向数据流，使用独立通道可避免影响常规通信，460800
高速播放稳定可靠。

正常用户用高层函数 play_frames() 即可，不必关心波特率切换细节。
"""
from __future__ import annotations

import time
from typing import Callable

from .errors import Aimika_bridgeConnectError, Aimika_bridgeProtocolError
from .transport import BAUDS, find_aimika_bridge_port

# 一帧 = 128×64 单色 = 1024 字节（8 页 × 128 列）
FRAME_BYTES = 1024


def _open_serial(port: str, baud: int, timeout: float = 2.0):
    import serial
    return serial.Serial(port, baudrate=baud, timeout=timeout, write_timeout=30.0)


def _drain_ok(ser, limit: float = 2.0) -> bool:
    """读到固件一行应答为止，确认是 OK。高速率下逐字节等换行即可。"""
    deadline = time.monotonic() + limit
    buf = bytearray()
    while time.monotonic() < deadline:
        ch = ser.read(1)
        if not ch:
            continue
        buf += ch
        if ch == b"\n":
            line = bytes(buf).decode("ascii", "replace").strip()
            return line == "OK" or line.startswith("OK ")
    return False


def play_frames(frames: list[bytes], *, port: str | None = None, baud: int = 460800,
                on_frame: Callable[[int, int], None] | None = None,
                delay: float = 0.0, clear_at_end: bool = True) -> float:
    """把帧列表高速推送到 OLED，返回实际耗时（秒）。

    参数：
        frames: 每帧 1024 字节的页格式数据（见 aimika_bridge.render.pack）。
        port: 串口；不给则自动发现板载 MCP2221（默认 USB 模式）。
        baud: 播放波特率，默认 460800（约 14fps）；115200 约 7fps。
        on_frame: 回调 (已播帧数, 总帧数)，用于打印进度。
        delay: 每帧额外延时秒。
        clear_at_end: 播完是否清屏并把波特率切回 115200（强烈建议保持 True）。

    说明：本函数在 115200 上发 BAUD 切到目标速率，然后关闭串口、
    以新速率重新打开（USB 转串口芯片必须重开才真正生效），逐帧推送；
    结束时发 OLEDCLR + BAUD 115200 并关串口，避免板子滞留在高速率。
    """
    for i, f in enumerate(frames):
        if len(f) != FRAME_BYTES:
            raise ValueError(f"第 {i} 帧应为 {FRAME_BYTES} 字节，实际 {len(f)}")
    if baud not in BAUDS:
        raise ValueError(f"波特率只能是 {BAUDS} 之一")

    if port is None:
        port = find_aimika_bridge_port()
        if not port:
            raise Aimika_bridgeConnectError("没有找到 AI 米卡串口，请用 port= 指定")

    # 固件当前应在 115200：发 BAUD 切到目标速率
    ser = _open_serial(port, 115200, timeout=0.5)
    try:
        time.sleep(0.2)
        ser.reset_input_buffer()
        ser.write(b"BAUD %d\n" % baud)
        time.sleep(0.4)
    finally:
        ser.close()

    # 以新速率重开（必须重开，改属性不生效）
    ser = _open_serial(port, baud, timeout=2.0)
    t0 = time.perf_counter()
    try:
        time.sleep(0.2)
        ser.reset_input_buffer()
        for i, frame in enumerate(frames):
            ser.write(b"OLEDFRAME *1024\n" + frame)
            if not _drain_ok(ser):              # 等固件回 OK，确认这帧收妥
                raise Aimika_bridgeProtocolError(f"第 {i + 1} 帧未收到 OK 应答")
            if delay:
                time.sleep(delay)
            if on_frame:
                on_frame(i + 1, len(frames))
    finally:
        elapsed = time.perf_counter() - t0
        if clear_at_end:
            ser.reset_input_buffer()
            ser.write(b"OLEDCLR\n")
            time.sleep(0.15)
            ser.write(b"BAUD 115200\n")         # 切回默认，避免滞留高速率
            time.sleep(0.4)
        ser.close()
    return elapsed
