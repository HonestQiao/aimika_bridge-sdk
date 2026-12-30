"""固件命令的 Python 封装：一条命令一个方法，返回解析好的值。

设备对象（LED、OLED……）只调用这一层，不自己拼命令行。想在板子上做 SDK 没封装的事，
可以用 ``aimika_bridge.board.command("I2CTR 6B 00 1")`` 直接发命令。
"""

from __future__ import annotations

import re
import statistics
import time

from .errors import Aimika_bridgeProtocolError
from .protocol import Protocol
from .transport import BAUDS

_kv = re.compile(r"([A-Za-z0-9]+)=(\S*)")


def parse_kv(text: str) -> dict[str, str]:
    return dict(_kv.findall(text))


def _int(d: dict[str, str], key: str, default: int | None = None) -> int:
    try:
        return int(d[key], 0) if d[key].lower().startswith("0x") else int(d[key])
    except (KeyError, ValueError):
        if default is None:
            raise Aimika_bridgeProtocolError(f"应答里缺少 {key}=：{d}")
        return default


class Bridge:
    def __init__(self, proto: Protocol):
        self._p = proto
        self.proto_version = 0

    @property
    def link(self):
        return self._p.link

    # ------------------------------------------------------------------ 基本
    def ping(self) -> float:
        """一次 PING 的往返时间（毫秒）。"""
        t0 = time.perf_counter()
        self._p.command("PING")
        return (time.perf_counter() - t0) * 1000.0

    def ping_ms(self, n: int = 20) -> dict[str, float]:
        xs = [self.ping() for _ in range(n)]
        return {"min": min(xs), "median": statistics.median(xs), "max": max(xs), "n": n}

    def hello(self) -> dict:
        r = self._p.command("HELLO")
        if not r.startswith("AIMIKA_BRIDGE "):
            raise Aimika_bridgeProtocolError(f"串口那头不是 aimika_bridge（HELLO 应答 {r!r}）")
        d = parse_kv(r[5:])
        fw = d["fw"]
        self.proto_version = int(d["proto"])
        dev = [int(x, 16) for x in d.get("dev", "").split(",") if x]
        # boot=BOOTLOADER|DIRECT（v1.2.0 起追加；旧固件没有该字段 → None）
        boot = d.get("boot", "").lower()
        if boot not in ("bootloader", "direct"):
            boot = None
        return {"fw": fw, "proto": self.proto_version, "baud": int(d["baud"]),
                "up_ms": int(d["up"]), "devices": dev, "boot": boot}

    def uptime_ms(self) -> int:
        return int(self._p.command("PING").split()[1])

    def reset_info(self) -> dict:
        """复位取证：这次是为什么复位的、上次运行了多久。

        固件应答形如 ``boots=1 pcon=3F cause=POR BOR  prev=up:1098 pcon:2F req:0``
        （复位原因逐个打印在 cause= 后面；prev=none 表示上电后第一次运行）。"""
        r = self._p.command("RSTINFO")
        m = re.match(r"boots=(\d+) pcon=([0-9A-Fa-f]+) cause=(.*?)\s*prev=up:(\d+) pcon:([0-9A-Fa-f]+) req:(\d+)$", r)
        prev: dict | None
        if m:
            prev = {"up_ms": int(m.group(4)), "pcon": m.group(5), "requested": int(m.group(6))}
        else:
            m = re.match(r"boots=(\d+) pcon=([0-9A-Fa-f]+) cause=(.*?)\s*prev=none$", r)
            prev = None
        if not m:
            raise Aimika_bridgeProtocolError(f"看不懂 RSTINFO 的应答：{r!r}")
        cause = [t for t in m.group(3).split() if t != "none"]
        return {"boots": int(m.group(1)), "pcon": m.group(2).upper(), "cause": cause, "prev": prev}

    def echo(self, text: str) -> str:
        return self._p.command("ECHO " + text)

    def set_baud(self, baud: int) -> None:
        if baud not in BAUDS:
            raise ValueError(f"波特率只能是 {BAUDS} 之一")
        self._p.command(f"BAUD {baud}", retries=0, timeout=2.0)   # 固件回 OK 之后才切换
        self.link.set_baud(baud)
        self._p.invalidate()

    def rx_counters(self) -> dict[str, int]:
        resp = self._p.command("RXCOUNT")
        # 固件/模拟器回的是 "<total裸数字> ovr=… ferr=…"（OK 前缀已被 Protocol.command 去掉）：
        # total 没有 key= 前缀，parse_kv 取不到，只能按第一个 token 取。
        toks = resp.split()
        if not toks or not toks[0].isdigit():
            raise Aimika_bridgeProtocolError(f"RXCOUNT 应答里没有 total：{resp}")
        d = parse_kv(resp)
        return {"total": int(toks[0]), "ovr": _int(d, "ovr"), "ferr": _int(d, "ferr"),
                "tdrop": _int(d, "tdrop"), "ldrop": _int(d, "ldrop"), "pdrop": _int(d, "pdrop")}

    def reset(self) -> None:
        """软复位板子（之后波特率回到 115200）。"""
        self._p.command("RESET", retries=0)
        self.link.set_baud(115200)
        self._p.invalidate()

    # ------------------------------------------------------------------ 输出
    def led(self, value: int) -> None:
        """0 最亮 … 1023 灭。同时关掉心跳闪灯。"""
        v = int(value)
        if not 0 <= v <= 1023:
            raise ValueError("LED 取值 0–1023")
        self._p.command(f"LED {v}")

    def led_blink(self, period_ms: int) -> None:
        if not 0 <= int(period_ms) <= 60000:
            raise ValueError("闪灯周期 0–60000 毫秒")
        self._p.command(f"BLINK {int(period_ms)}")

    def tone(self, dev: int, hz: int, ms: int = 0, duty: int | None = None) -> None:
        """dev：1 蜂鸣器、2 扬声器。ms=0 一直响到 tone_stop()。duty 占空比 %（省略用默认）。"""
        line = f"TONE {int(dev)} {int(hz)} {int(ms)}"
        if duty is not None:
            line += f" {int(duty)}"
        self._p.command(line)

    def tone_stop(self) -> None:
        self._p.command("TONE 0")

    def tone_measure(self, dev: int) -> dict[str, int]:
        """让固件实测某一路正在发出的频率（阻塞：30Hz 时约 0.6 秒；量扬声器时蜂鸣器必须静默）。"""
        r = self._p.command(f"TONEM {int(dev)}", timeout=3.0)
        parts = r.split()
        d = parse_kv(r)
        if not parts or not parts[0].isdigit() or "n" not in d or "tt" not in d:
            raise Aimika_bridgeProtocolError(f"看不懂 TONEM 的应答：{r!r}")
        return {"hz": int(parts[0]), "edges": int(d["n"]), "ticks": int(d["tt"])}

    def motor(self, ms: int) -> None:
        """ms=0 立即停；否则最多转 ms 毫秒（固件封顶 2000）后自停。"""
        self._p.command(f"MOTOR {int(ms)}")

    def melody(self, dev: int, notes: bytes) -> None:
        """下发音符表（每个音符 4 字节：频率 uint16 小端 + 时长 uint16 小端，频率 0 为休止）并开始播放。"""
        if not notes or len(notes) % 4:
            raise ValueError("音符表必须是 4 的倍数个字节")
        self._p.command(f"MELODY {int(dev)} *{len(notes)}", payload=notes, retries=0,
                        timeout=max(1.0, len(notes) / 2000.0))

    def melody_status(self) -> dict[str, int]:
        d = parse_kv(self._p.command("MELODY"))
        return {"done": _int(d, "done"), "pos": _int(d, "pos"), "total": _int(d, "total")}

    # ------------------------------------------------------------------ 输入
    def keys(self) -> tuple[int, int, int]:
        """(当前按下的位图, 自上次读取以来按下过的位图, 松开过的位图)。位定义见 consts.BUTTON_BITS。"""
        r = self._p.command("KEYS")
        if "=" in r:
            d = parse_kv(r)
            return int(d["cur"], 16), int(d["press"], 16), int(d["rel"], 16)
        return int(r, 16), 0, 0                      # 旧协议（proto 2）只有当前状态

    def adc(self, channel: int) -> int:
        return int(self._p.command(f"ADC {int(channel)}").split()[0])

    def i2c_scan(self) -> list[int]:
        return [int(x, 16) for x in self._p.command("I2CSCAN", timeout=2.0).split(",") if x.strip()]

    def i2c_xfer(self, addr: int, write: bytes = b"", read: int = 0) -> bytes:
        """任意 I2C 事务：写 → 重复起始 → 读。器件无应答抛 Aimika_bridgeCommandError（message 含 st=2）。"""
        if not 0 <= addr <= 0x7F or len(write) > 16 or not 0 <= read <= 32:
            raise ValueError("I2CTR 限制：地址 0–0x7F，最多写 16 字节、读 32 字节")
        line = f"I2CTR {addr} {len(write)} {read}"        # 固件的数值参数一律十进制，只有数据字节是十六进制
        if write:
            line += " " + " ".join(f"{b:02X}" for b in write)   # 固件逐个 token 解析：字节之间必须有空格
        r = self._p.command(line, timeout=2.0)
        return bytes.fromhex(r) if r else b""

    def sram_write(self, addr: int, data: bytes) -> None:
        self._sram(addr, data, write=True)

    def sram_read(self, addr: int, n: int) -> bytes:
        return self._sram(addr, n, write=False)

    def _sram(self, addr: int, x, write: bool):
        size = len(x) if write else int(x)
        if not 0 <= addr <= 0x1FFFF or size < 0 or addr + size > 0x20000:
            raise ValueError("SRAM 地址范围 0–131071")
        chunks = bytearray()
        pos = addr
        left = size
        while left > 0:
            n = min(left, 4096)
            timeout = 2.0 + n / max(self.link.baud / 10.0, 1000.0)
            if write:
                self._p.command(f"SRAMW {pos} *{n}", payload=bytes(x[pos - addr:pos - addr + n]), timeout=timeout)
            else:
                chunks += self._p.binary(f"SRAMR {pos} {n}", n, timeout=timeout)
            pos += n
            left -= n
        return bytes(chunks)

    # ------------------------------------------------------------------ OLED
    def oled_init(self) -> None:
        self._p.command("OLEDINIT", timeout=3.0)     # 固件里约 350ms（复位脉冲 + 初始化）

    def oled_page(self, page: int, data: bytes) -> None:
        if not 0 <= page <= 7 or len(data) != 128:
            raise ValueError("OLEDPAGE 需要 0–7 页、128 字节")
        self._p.command(f"OLEDPAGE {page} *128", payload=data)

    def oled_frame(self, data: bytes) -> None:
        if len(data) != 1024:
            raise ValueError("OLEDFRAME 需要 1024 字节")
        self._p.command("OLEDFRAME *1024", payload=data, timeout=2.0)

    def oled_clear(self) -> None:
        self._p.command("OLEDCLR")

    def oled_display(self, on: bool) -> None:
        self._p.command("OLEDON" if on else "OLEDOFF")

    def oled_contrast(self, value: int) -> None:
        if not 0 <= int(value) <= 255:
            raise ValueError("对比度 0–255")
        self._p.command(f"OLEDCON {int(value)}")

    def oled_invert(self, on: bool) -> None:
        self._p.command(f"OLEDINV {int(bool(on))}")

    # ------------------------------------------------------------------ 红外
    def ir_start(self) -> None:
        self._p.command("IRSTART")

    def ir_read(self) -> tuple[list[tuple[int, int]], int]:
        """返回 ([(时间戳, 电平), ...], 丢弃数)。时间戳单位 0.5µs（32 位）。"""
        r = self._p.command("IRREAD")
        body, _, tail = r.partition(" drop=")
        edges = [(int(t, 16), int(lv)) for t, lv in (item.split("/") for item in body.split(",") if item)] \
            if body and body != "none" else []
        return edges, int(tail) if tail.isdigit() else 0

    # ------------------------------------------------------------------ 直接发命令
    def command(self, line: str, payload: bytes | None = None, timeout: float | None = None) -> str:
        """发任意命令，返回 OK 后面的文本。固件回 ERR 时抛 Aimika_bridgeCommandError。"""
        return self._p.command(line, payload=payload, timeout=timeout)
