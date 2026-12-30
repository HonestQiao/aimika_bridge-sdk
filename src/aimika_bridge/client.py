"""Aimika_bridge：SDK 的入口。

    from aimika_bridge import Aimika_bridge
    with Aimika_bridge() as b:                       # 自动找板子（USB VID:PID 04D8:00DD）、握手
        b.oled.text("你好，米卡").show()
        print(b.buttons.wait(timeout=5))    # 等按键
    with Aimika_bridge(simulate=True) as b:          # 没有板子：用模拟器
        ...
"""

from __future__ import annotations

import os
import time

from .board import Bridge
from .consts import BUZZER_HZ, SPEAKER_HZ
from .devices import Audio, Buttons, Ir, Led, Motor, Oled
from .errors import Aimika_bridgeConnectError, Aimika_bridgeError, Aimika_bridgeFirmwareError, Aimika_bridgeTimeout
from .firmware import FIRMWARE_REPO, HEX_NAME
from .protocol import Protocol
from .sensors import Adc, Eeprom, Imu, Light, Power, Rtc, Sht40, Tcn75, read_all
from .sim import LoopbackLink, VirtualFirmware
from .transport import BAUDS, DEFAULT_BAUD, PortInfo, SerialLink, discover_ports

DEFAULT = object()                       # "没有指定，用默认值"


class Aimika_bridge:
    """一块 AI 米卡。不传参数就自动找板子；``simulate=True`` 用模拟器。"""

    def __init__(self, port: str | None = None, *, baud: int = DEFAULT_BAUD, simulate: bool = False,
                 timeout: float = 1.0, require_proto: int = 1):
        self._port = port or os.environ.get("AIMIKA_BRIDGE_PORT") or None
        self._baud = int(baud)
        if self._baud not in BAUDS:
            raise ValueError(f"波特率只能是 {BAUDS} 之一")
        self._simulate = bool(simulate)
        self._timeout = float(timeout)
        self._require_proto = int(require_proto)
        self._handshake_baud = self._baud
        self.board: Bridge | None = None
        self.proto: Protocol | None = None
        self.info: dict = {}
        self.sim: VirtualFirmware | None = None
        self.port: str | None = None
        self.led: Led | None = None
        self.oled: Oled | None = None
        self.buttons: Buttons | None = None
        self.buzzer: Audio | None = None
        self.speaker: Audio | None = None
        self.motor: Motor | None = None
        self.ir: Ir | None = None
        self.sht40: Sht40 | None = None
        self.tcn75: Tcn75 | None = None
        self.light: Light | None = None
        self.imu: Imu | None = None
        self.power: Power | None = None
        self.rtc: Rtc | None = None
        self.eeprom: Eeprom | None = None
        self.adc: Adc | None = None

    # ------------------------------------------------------------------ 连接
    @staticmethod
    def ports() -> list[PortInfo]:
        """电脑上的串口列表，AI 米卡排在最前。"""
        return discover_ports()

    def _pick_port(self) -> str:
        if self._port:
            return self._port
        cands = [p for p in discover_ports() if p.is_aimika_bridge]
        if not cands:
            raise Aimika_bridgeConnectError("没有找到 AI 米卡（USB VID:PID 04D8:00DD）。检查 USB 线插好没有、"
                                   "板子电源开关有没有打开；也可以用 Aimika_bridge(port=\"/dev/cu.usbmodem…\") 指定串口")
        if len(cands) > 1:
            raise Aimika_bridgeConnectError("找到不止一块板子：" + "；".join(p.describe() for p in cands)
                                   + "。请用 Aimika_bridge(port=...) 指定其中一个")
        return cands[0].device

    def _handshake(self, proto: Protocol, link: SerialLink) -> int:
        """在候选波特率里找到固件，返回找到的那一档。上电是 115200，但上一个程序可能把它改掉了。"""
        order = [self._baud] + [b for b in BAUDS if b != self._baud]
        for sweep in range(2):
            for b in order:
                link.set_baud(b)
                try:
                    proto.sync(timeout=0.3, attempts=1)
                    return b
                except Aimika_bridgeTimeout:
                    pass
            time.sleep(0.7)       # 用错波特率发的字节可能让固件在等一段载荷：等它 500ms 超时放弃，再扫一遍
        raise Aimika_bridgeConnectError(f"串口 {link.port} 打开了，但板子不回话（试过波特率 {'/'.join(map(str, order))}）。"
                               "板上是不是 aimika_bridge 固件？")

    def connect(self) -> "Aimika_bridge":
        if self.board is not None:
            return self
        if self._simulate:
            link = LoopbackLink(VirtualFirmware())
            link.open()
            proto = Protocol(link, timeout=self._timeout)
            proto.sync()
            self._handshake_baud = self._baud
        else:
            link = SerialLink(self._pick_port(), self._baud)
            link.open()
            proto = Protocol(link, timeout=self._timeout)
            try:
                self._handshake_baud = self._handshake(proto, link)
            except Exception:
                link.close()
                raise
        board = Bridge(proto)
        try:
            info = board.hello()
            if info["proto"] < self._require_proto:
                raise Aimika_bridgeFirmwareError(
                    f"板上的固件是 aimika_bridge v{info['fw']}（协议 {info['proto']}），这个版本的 SDK 要协议 "
                    f"{self._require_proto}。请从固件仓库 {FIRMWARE_REPO} 获取 {HEX_NAME} 重新烧录")
            if not self._simulate and self._handshake_baud != self._baud:
                board.set_baud(self._baud)
        except Exception:
            link.close()
            raise
        self.board, self.proto, self.info = board, proto, info
        self.sim = link.fw if self._simulate else None
        self.port = getattr(link, "port", None)
        self.led = Led(board)
        self.oled = Oled(board)
        self.buttons = Buttons(board)
        self.buzzer = Audio(board, 1, BUZZER_HZ)
        self.speaker = Audio(board, 2, SPEAKER_HZ)
        self.motor = Motor(board)
        self.ir = Ir(board)
        self.sht40 = Sht40(board)
        self.tcn75 = Tcn75(board)
        self.light = Light(board)
        self.imu = Imu(board)
        self.power = Power(board)
        self.rtc = Rtc(board)
        self.eeprom = Eeprom(board)
        self.adc = Adc(board)
        return self

    @property
    def connected(self) -> bool:
        return self.board is not None

    def close(self) -> None:
        if self.proto is None:
            return
        link = self.proto.link
        try:
            if not self._simulate and link.baud != self._handshake_baud:
                try:
                    self.board.set_baud(self._handshake_baud)     # 走之前把波特率改回去
                except Aimika_bridgeError:
                    pass
        finally:
            link.close()
            self.board = self.proto = None
            self.sim = None

    def __enter__(self) -> "Aimika_bridge":
        return self.connect()

    def __exit__(self, *exc) -> bool:
        self.close()
        return False

    def __repr__(self) -> str:
        if self.board is None:
            return "<Aimika_bridge 未连接>"
        where = "模拟器" if self._simulate else (self.port or "串口")
        return f"<Aimika_bridge {where} 固件 v{self.info.get('fw')} 协议 {self.info.get('proto')}>"

    # ------------------------------------------------------------------ 状态与自检
    @property
    def fw_version(self) -> str:
        return self.info.get("fw", "")

    @property
    def uptime_ms(self) -> int:
        """板子这次上电以来跑了多少毫秒。"""
        return self.board.uptime_ms()

    def ping_ms(self, n: int = 20) -> dict[str, float]:
        return self.board.ping_ms(n)

    def reset_info(self) -> dict:
        return self.board.reset_info()

    def i2c_scan(self) -> list[int]:
        return self.board.i2c_scan()

    def rx_counters(self) -> dict[str, int]:
        return self.board.rx_counters()

    def sensors(self, imu_samples: int = 10) -> dict:
        """把不用配置的传感器读一遍：温湿度、板温、加速度、陀螺、电源电压、时钟、ADC。"""
        return read_all(self.board, imu_samples)

    def temperature(self) -> float:
        """SHT40 的温度（°C）。"""
        return self.sht40.read()[0]

    def humidity(self) -> float:
        return self.sht40.read()[1]

    def stop_all(self) -> None:
        """停掉所有声音、马达和闪灯。程序退出前调一下最稳妥。"""
        self.board.tone_stop()
        self.board.motor(0)
        self.board.led(1023)

