"""纯 Python 的虚拟固件：不接板子时，在电脑上模仿 aimika_bridge 的命令行为。

SDK 的模拟模式走的就是它——同一套 Protocol、同一条代码路径，只是把串口换成了内存里的回环。
命令按固件 main.c 的做法逐条实现（包括参数检查和错误码），所以没有硬件也能开发、做单元测试、演示。
传感器给的是一组合理的固定"环境值"，可以用 ``aimika_bridge.simulate(sim).env[...]`` 改。
"""

from __future__ import annotations

import time
from collections import deque

from .consts import BUTTON_BITS, IR_DEVICES, SRAM_SIZE
from .transport import BAUDS, DEFAULT_BAUD, Link

FW_VERSION = "1.2.0"
PROTO_VERSION = 1
FB_ADDR = 0x400            # OLED 帧缓冲放在 SRAM 的这里
MELODY_ADDR = 0x1000       # 旋律音符表放在 SRAM 的这里
MELODY_MAX = 256           # 最多 256 个音符（每个 4 字节）
TICK_US = 0.5              # 红外时间戳的单位（TMR1 @2MHz）


def crc8(data: bytes) -> int:
    """SHT40 的 CRC-8：多项式 0x31，初值 0xFF。"""
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def _tok(s: str) -> tuple[str, str]:
    """照固件的 tok()：跳过前导空格，取到下一个空格为止；第二个返回值是余下的原文。"""
    i = 0
    while i < len(s) and s[i] == " ":
        i += 1
    j = i
    while j < len(s) and s[j] != " ":
        j += 1
    return s[i:j], s[j + 1:] if j < len(s) else s[j:]


def _u32(s: str) -> int | None:
    """照固件的 parse_u32：只认十进制数字，空串或夹着别的字符都不算。"""
    return int(s) if s.isascii() and s.isdigit() else None


def _hex2(v: int) -> str:
    return format(v, "02X")


def nec_pulses(addr: int, cmd: int, repeat: bool = False) -> list[tuple[int, int]]:
    """造一段 NEC 波形：[(电平, 微秒)]。供 ir_send() 用。"""
    ps = [(0, 9000), (1, 2250 if repeat else 4500)]
    if repeat:
        return ps
    if addr <= 0xFF:                        # 标准 NEC：地址 + 地址反码 + 命令 + 命令反码
        v = addr | ((addr ^ 0xFF) & 0xFF) << 8 | (cmd & 0xFF) << 16 | ((cmd ^ 0xFF) & 0xFF) << 24
    else:                                   # 扩展 NEC：16 位地址 + 命令 + 命令反码
        v = addr & 0xFFFF | (cmd & 0xFF) << 16 | ((cmd ^ 0xFF) & 0xFF) << 24
    for i in range(32):
        ps.append((0, 560))
        ps.append((1, 1690 if (v >> i) & 1 else 560))
    ps.append((0, 560))                       # 停止位：最后一个 560µs 的低脉冲，它的下降沿给最后一个位收尾
    return ps


class VirtualFirmware:
    """aimika_bridge 的软件模型。只做两件事：feed() 吃电脑发来的字节并吐出应答；按时间推进作业。"""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._boots = 1
        self._prev = None                     # 上一次运行留下的现场
        self.boot_mode = "DIRECT"             # HELLO 的 boot= 字段；测试可改成 BOOTLOADER
        self.sram = bytearray(SRAM_SIZE)
        self.eeprom50 = bytearray(16 * 1024)  # 24C128
        self.eeprom57 = bytearray(64)         # MCP79410 内置 EEPROM
        self.sound_log: list[tuple[int, int, int, int]] = []    # (uptime_ms, dev, hz, ms)
        self.env = {
            "temp_c": 23.5, "humidity": 45.0, "tcn75_c": 23.5,
            "accel": (0, 0, 2048), "gyro": (0, 0, 0), "imu_temp_c": 30.0,
            "light": (120, 30, 12),          # ALS DATA0, DATA1, PS
            "vbus": (4.815, 4.820, 0.134, 0.087),
            "adc": {0: 512, 2: 300, 60: 0, 61: 336, 62: 640, 63: 320},
            "rtc": (2026, 2, 13, 10, 0, 0),  # 板上那块 RTC 从没对过时间
        }
        self.keys_raw = 0                     # "引脚电平"：位为 1 表示按下
        self._key_cur = 0
        self._key_press = 0
        self._key_rel = 0
        self._taps: dict[str, float] = {}
        self._e50_addr = 0                      # 24C128 顺序读的地址指针
        self._regs: dict[int, bytearray] = {}  # 各器件回显的配置寄存器
        self._reset("POR")

    # ------------------------------------------------------------------ 时间与复位
    def uptime_ms(self) -> int:
        return int((self._clock() - self._boot) * 1000)

    def _reset(self, cause: str) -> None:
        self.cause = cause
        self._boot = self._clock()
        self.baud = DEFAULT_BAUD
        self.led_value = 1023
        self.blink_period = 1000              # 固件开机后每秒闪一下，表示自己在跑
        self._blink_last = 0
        self._blink_lit_until = -1
        self.frame = bytearray(1024)          # OLED 显存（页格式）
        self.oled_on = True
        self.oled_contrast = 0x7F
        self.oled_inverted = False
        self.tone = {1: None, 2: None}        # dev → (hz, 到期时刻 ms；0 = 一直响)
        self.motor_until = 0
        self.melody = None                    # {"dev", "notes", "pos", "next"}
        self._ir: deque = deque(maxlen=32)
        self.ir_drop = 0
        self._ir_t = 0
        self._ir_pending: list[tuple[float, int]] = []   # realtime 模式下还没放出的边沿
        self.rx_total = 0
        self.line_drop = 0
        self.pay_drop = 0
        self.hb_period = 0
        self._hb_last = 0
        self._line = bytearray()
        self._line_t = 0.0
        self._ovf = False
        self._pay = None
        self._out = bytearray()               # 固件主动发出的字节（HB、超时错误）
        self.pac_refreshed = False

    # ------------------------------------------------------------------ 按时间推进（对应固件主循环）
    def _tick(self) -> None:
        now = self._clock()
        if self._pay is not None and now - self._pay["t"] > 0.5:
            self._out += b"ERR 5 payload timeout\r\n"
            self.pay_drop += self._pay["need"] - self._pay["got"]
            self._pay = None
        if self._line and now - self._line_t > 2.0:
            self._out += b"ERR 7 line timeout\r\n"
            self.line_drop += len(self._line)
            self._line.clear()
        while self._ir_pending and self._ir_pending[0][0] <= now:
            due, level = self._ir_pending.pop(0)
            self._ir_edge(level, int(round((due - self._boot) * 1e6 / TICK_US)))   # 用计划时刻，不用放出时刻
        up = self.uptime_ms()
        for name, until in list(self._taps.items()):
            if up >= until:
                self.release(name)
        cur = self.keys_raw
        if cur != self._key_cur:
            changed = cur ^ self._key_cur
            self._key_press |= changed & cur
            self._key_rel |= changed & ~cur
            self._key_cur = cur
        for dev in (1, 2):
            t = self.tone[dev]
            if t and t[1] and up >= t[1]:
                self.tone[dev] = None
        if self.motor_until and up >= self.motor_until:
            self.motor_until = 0
        m = self.melody
        if m:
            notes = m["notes"]
            while m["pos"] < len(notes) and up >= m["next"]:
                self._note(m["dev"], *notes[m["pos"]], up=m["next"])   # 按计划时刻记：主机来晚了，音符也算准点响过
                m["next"] += notes[m["pos"]][1]
                m["pos"] += 1
        if self.blink_period and up - self._blink_last >= self.blink_period:
            self._blink_last = up
            self._blink_lit_until = up + 50
        if self.hb_period and up - self._hb_last >= self.hb_period:
            self._hb_last = up
            self._out += f"HB {up}\r\n".encode()

    def _note(self, dev: int, hz: int, ms: int, up: int | None = None) -> None:
        up = self.uptime_ms() if up is None else up
        if hz:
            self.tone[dev] = (hz, up + ms)
            self.sound_log.append((up, dev, hz, ms))
        else:
            self.tone[dev] = None

    # ------------------------------------------------------------------ 给测试和演示用的钩子
    def press(self, name: str) -> None:
        self.keys_raw |= BUTTON_BITS[name]

    def release(self, name: str) -> None:
        self.keys_raw &= ~BUTTON_BITS[name] & 0x3F
        self._taps.pop(name, None)

    def tap(self, name: str, ms: int = 80) -> None:
        """模拟按一下：现在按下，ms 毫秒后自动松开。"""
        self.press(name)
        self._taps[name] = self.uptime_ms() + ms

    def ir_send(self, addr: int, cmd: int, repeat: bool = False, realtime: bool = False) -> None:
        """模拟遥控器发一帧 NEC（或一个重复码）。

        realtime=False：边沿立刻全部进缓冲（时间戳按波形时长排）；一帧 NEC 有 67 个边沿，超过缓冲的 32 项。
        realtime=True：按真实节奏每隔一段时间放一个边沿进来，由 _tick() 在主机每次来读时放出——
        这样 SDK 边收边读的流程可以照原样测。"""
        if not realtime:
            for level, us in nec_pulses(addr, cmd, repeat):
                self._ir_edge(level)
                self._ir_t += int(round(us / TICK_US))
            return
        t = self._clock()
        for level, us in nec_pulses(addr, cmd, repeat):
            self._ir_pending.append((t, level))
            t += us / 1e6

    def _ir_edge(self, level: int, t: int | None = None) -> None:
        """记一个边沿。t 是 32 位时间戳（0.5µs 拍）；不给就用上一次的时间戳往后接着排的 _ir_t。"""
        if t is None:
            t = self._ir_t
        self._ir_t = t
        if len(self._ir) >= self._ir.maxlen:
            self.ir_drop += 1
        else:
            self._ir.append((t & 0xFFFFFFFF, level & 1))

    def sounding(self) -> dict[int, int]:
        """当前正在响的 {dev: hz}。"""
        self._tick()
        return {d: t[0] for d, t in self.tone.items() if t}

    # ------------------------------------------------------------------ 吃字节
    def feed(self, data: bytes) -> bytes:
        """电脑发来的字节进来，固件的应答字节出去。"""
        self._tick()
        out = bytearray()
        for b in data:
            self.rx_total += 1
            now = self._clock()
            if self._pay is not None:
                p = self._pay
                p["buf"].append(b)
                p["got"] += 1
                p["t"] = now
                if p["got"] >= p["need"]:
                    out += self._payload_done()
                continue
            if b == 13:
                continue
            if b == 10:
                line = bytes(self._line)
                self._line.clear()
                self._ovf = False
                if line:
                    out += self._handle(line.decode("ascii", "replace"))
                continue
            if len(self._line) >= 95:
                self._ovf = True
            elif not self._ovf:
                self._line.append(b)
            self._line_t = now
        self._tick()
        res = bytes(self._out) + bytes(out)
        self._out.clear()
        return res

    def _payload_done(self) -> bytes:
        p = self._pay
        self._pay = None
        buf = bytes(p["buf"])
        if p["kind"] == "sram":
            a = p["addr"]
            n = min(len(buf), SRAM_SIZE - a)
            self.sram[a:a + n] = buf[:n]
        elif p["kind"] == "oled":
            self.frame[p["page"] * 128:(p["page"] + 1) * 128] = buf
        elif p["kind"] == "frame":
            self.frame[:] = buf
        elif p["kind"] == "melody":
            notes = [(buf[i] | buf[i + 1] << 8, buf[i + 2] | buf[i + 3] << 8) for i in range(0, len(buf), 4)]
            self.sram[MELODY_ADDR:MELODY_ADDR + len(buf)] = buf
            self.melody = {"dev": p["dev"], "notes": notes, "pos": 0, "next": self.uptime_ms()}
            self.tone[p["dev"]] = None
        return b"OK\r\n"

    def _pay_arm(self, kind: str, need: int, **kw) -> None:
        self._pay = {"kind": kind, "need": need, "got": 0, "buf": bytearray(), "t": self._clock(), **kw}

    # ------------------------------------------------------------------ 一条命令
    def _handle(self, line: str) -> bytes:
        star = line.find("*")
        plen = None
        if star >= 0:
            plen = _u32(line[star + 1:])
            line = line[:star]
        cmd, arg = _tok(line)
        if not cmd:
            return b""
        c = cmd.upper()

        if c == "PING":
            return f"OK PONG {self.uptime_ms()}\r\n".encode()
        if c == "HELLO":
            dev = ",".join(_hex2(a) for a in IR_DEVICES)
            return (f"OK AIMIKA_BRIDGE fw={FW_VERSION} proto={PROTO_VERSION} baud={self.baud}"
                    f" up={self.uptime_ms()} dev={dev} mode=USB boot={self.boot_mode}\r\n").encode()
        if c == "ECHO":
            return ("OK " + arg + "\r\n").encode("ascii", "replace")
        if c == "BAUD":
            v = _u32(_tok(arg)[0])
            if v not in BAUDS:
                return b"ERR 2 bad baud\r\n"
            self.baud = v
            return b"OK\r\n"
        if c == "DUMP":
            v = _u32(_tok(arg)[0])
            if v is None or v > 65535:
                return b"ERR 2 bad count\r\n"
            return bytes(i & 0xFF for i in range(v))
        if c == "RXCOUNT":
            return f"OK {self.rx_total} ovr=0 ferr=0 tdrop=0 ldrop={self.line_drop} pdrop={self.pay_drop}\r\n".encode()
        if c == "RXLINE":
            return b"OK rb6=1 rb7=1 low_ms=0\r\n"
        if c == "LED":
            v = _u32(_tok(arg)[0])
            if v is None or v > 1023:
                return b"ERR 2 bad arg\r\n"
            self.blink_period = 0
            self.led_value = v
            return b"OK\r\n"
        if c == "BLINK":
            v = _u32(_tok(arg)[0])
            if v is None or v > 60000:
                return b"ERR 2 bad arg\r\n"
            self.blink_period = v
            self._blink_last = self.uptime_ms()
            self.led_value = 1023
            return b"OK\r\n"
        if c == "HB":
            v = _u32(_tok(arg)[0])
            if v is None or v > 60000:
                return b"ERR 2 bad arg\r\n"
            self.hb_period = v
            self._hb_last = self.uptime_ms()
            return b"OK\r\n"
        if c == "I2CSCAN":
            return ("OK " + ",".join(_hex2(a) for a in sorted(IR_DEVICES)) + "\r\n").encode()
        if c == "ADC":
            v = _u32(_tok(arg)[0]) or 0
            if v != 0 and v != 2 and not 60 <= v <= 63:
                return b"ERR 2 bad channel\r\n"
            return f"OK {self.env['adc'][v]}\r\n".encode()
        if c == "I2CTR":
            return self._i2ctr(arg)
        if c == "KEYS":
            r = f"OK cur={_hex2(self._key_cur)} press={_hex2(self._key_press)} rel={_hex2(self._key_rel)}\r\n"
            self._key_press = 0
            self._key_rel = 0
            return r.encode()
        if c == "PINS":
            up = self.uptime_ms()
            k = self.keys_raw
            lit = self.led_value < 1023 or self._blink_last <= up < self._blink_lit_until
            a = (0x80 if not k & 0x01 else 0) | (0x40 if not k & 0x02 else 0) | 0x20 \
                | (0x10 if not lit else 0) | (0x02 if not k & 0x20 else 0)
            b = 0x01 | 0xC0 | (0x10 if not k & 0x10 else 0) | (0x20 if self.motor_until else 0)
            cc = 0x38 | (0x01 if not k & 0x08 else 0) | (0x02 if not k & 0x04 else 0)
            return f"OK A={_hex2(a)} B={_hex2(b)} C={_hex2(cc)}\r\n".encode()
        if c == "SRAMTEST":
            return b"OK\r\n"
        if c == "SRAMW":
            v = _u32(_tok(arg)[0])
            if v is None or v > 0x1FFFF or plen is None or not 0 < plen <= 65535:
                return b"ERR 2 bad arg\r\n"
            self._pay_arm("sram", plen, addr=v)
            return b""
        if c == "SRAMR":
            v = _u32(_tok(arg)[0])
            v2 = _u32(_tok(arg)[1]) if v is not None else None
            if v is None or v > 0x1FFFF:
                return b"ERR 2 bad arg\r\n"
            if v2 is None or not 0 < v2 <= 65535:
                return b"ERR 2 bad count\r\n"
            return bytes(self.sram[v:v + v2])
        if c == "RSTINFO":
            s = f"OK boots={self._boots} pcon=3F cause={self.cause}  prev="
            if self._prev:
                s += f"up:{self._prev[0]} pcon:3F req:{self._prev[1]}"
            else:
                s += "none"
            return (s + "\r\n").encode()
        if c == "OLEDINIT":
            self.frame[:] = bytes(1024)
            self.oled_on = True
            self.oled_contrast = 0x7F
            self.oled_inverted = False
            return b"OK\r\n"
        if c == "OLEDPAGE":
            v = _u32(_tok(arg)[0])
            if v is None or v > 7 or plen != 128:
                return b"ERR 2 bad arg\r\n"
            self._pay_arm("oled", 128, page=v)
            return b""
        if c == "OLEDFRAME":
            if plen != 1024:
                return b"ERR 2 need *1024\r\n"
            self._pay_arm("frame", 1024)
            return b""
        if c == "OLEDCLR":
            self.frame[:] = bytes(1024)
            return b"OK\r\n"
        if c in ("OLEDON", "OLEDOFF"):
            self.oled_on = c == "OLEDON"
            return b"OK\r\n"
        if c == "OLEDCON":
            v = _u32(_tok(arg)[0])
            if v is None or v > 255:
                return b"ERR 2 bad arg\r\n"
            self.oled_contrast = v
            return b"OK\r\n"
        if c == "OLEDINV":
            v = _u32(_tok(arg)[0])
            if v is None or v > 1:
                return b"ERR 2 bad arg\r\n"
            self.oled_inverted = bool(v)
            return b"OK\r\n"
        if c == "TONE":
            return self._tone(arg)
        if c == "TONEM":
            return self._tonem(arg)
        if c == "MELODY":
            return self._melody(arg, plen)
        if c == "MOTOR":
            v = _u32(_tok(arg)[0])
            if v is None:
                return b"ERR 2 bad arg\r\n"
            self.motor_until = self.uptime_ms() + min(v, 2000) if v else 0
            return b"OK\r\n"
        if c == "IRSTART":
            self._ir.clear()
            self.ir_drop = 0
            self._ir_t = self.uptime_ms() * 2000
            return b"OK\r\n"
        if c == "IRREAD":
            items = ",".join(f"{t:08X}/{lv}" for t, lv in self._ir) or "none"
            self._ir.clear()
            return f"OK {items} drop={self.ir_drop}\r\n".encode()
        if c == "TMR1":
            return f"OK d={20000 + self.uptime_ms() % 7}\r\n".encode()
        if c == "RESET":
            self._prev = (self.uptime_ms(), 1)
            self._boots += 1
            self._reset("RESET-INST")
            return b"OK\r\n"
        return b"ERR 1 unknown\r\n"

    def _tone(self, arg: str) -> bytes:
        dev_s, rest = _tok(arg)
        dev = _u32(dev_s)
        if dev is None or dev > 2:
            return b"ERR 2 bad device\r\n"
        if dev == 0:
            self.tone[1] = self.tone[2] = None
            self.melody = None
            return b"OK\r\n"
        hz_s, rest = _tok(rest)
        hz = _u32(hz_s)
        if hz == 0:                             # 只停这一路
            if self.melody and self.melody["dev"] == dev:
                self.melody = None
            self.tone[dev] = None
            return b"OK\r\n"
        if hz is None or not 30 <= hz <= 10000:
            return b"ERR 2 bad freq\r\n"
        if dev == 2 and hz < 490:
            return b"ERR 2 sp2 min 490\r\n"
        ms_s, rest = _tok(rest)
        ms = _u32(ms_s)
        if ms is None or ms > 60000:
            return b"ERR 2 bad ms\r\n"
        duty_s, _ = _tok(rest)
        duty = _u32(duty_s) if duty_s else 0
        if duty is None or duty > 100:
            return b"ERR 2 bad duty\r\n"
        self.melody = None                      # 手动发声打断旋律
        self._note(dev, hz, ms if ms else 0)
        return b"OK\r\n"

    def _tonem(self, arg: str) -> bytes:
        v = _u32(_tok(arg)[0])
        if v is None or not 1 <= v <= 2:
            return b"ERR 2 bad device\r\n"
        if v == 2 and self.tone[1]:
            return b"ERR 9 sp1 busy\r\n"
        self._tick()
        hz = self.tone[v][0] if self.tone[v] else 0
        tt = int(round(100 * 1_000_000 / hz / TICK_US)) if hz else 0
        return f"OK {hz} n={100 if hz else 0} tt={tt}\r\n".encode()

    def _melody(self, arg: str, plen: int | None) -> bytes:
        dev_s, _ = _tok(arg)
        dev = _u32(dev_s) if dev_s else None
        if plen is None:                        # 查询
            m = self.melody
            if not m:
                return b"OK done=1 pos=0 total=0\r\n"
            self._tick()
            done = m["pos"] >= len(m["notes"]) and self.uptime_ms() >= m["next"]
            return f"OK done={int(done)} pos={m['pos']} total={len(m['notes'])}\r\n".encode()
        if dev not in (1, 2):
            return b"ERR 2 bad device\r\n"
        if not 0 < plen <= MELODY_MAX * 4 or plen % 4:
            return b"ERR 2 need *4n\r\n"             # 与固件同一句话
        self.tone[1] = self.tone[2] = None
        self._pay_arm("melody", plen, dev=dev)
        return b""

    # ------------------------------------------------------------------ I2C 器件模型
    def _i2ctr(self, arg: str) -> bytes:
        a_s, arg = _tok(arg)
        addr = _u32(a_s)
        if addr is None or addr > 0x7F:
            return b"ERR 2 bad addr\r\n"
        wl_s, arg = _tok(arg)
        wlen = _u32(wl_s)
        if wlen is None or wlen > 16:
            return b"ERR 2 bad wlen\r\n"
        rl_s, arg = _tok(arg)
        rlen = _u32(rl_s)
        if rlen is None or rlen > 32:
            return b"ERR 2 bad rlen\r\n"
        wb = bytearray()
        for _ in range(wlen):
            hx, arg = _tok(arg)
            try:
                if len(hx) != 2:
                    return b"ERR 2 bad data\r\n"
                wb.append(int(hx, 16))
            except ValueError:
                return b"ERR 2 bad data\r\n"
        data = self.i2c_transfer(addr, bytes(wb), rlen)
        if data is None:
            return b"ERR 3 i2c st=2\r\n"
        return ("OK " + "".join(_hex2(b) for b in data) + "\r\n").encode()

    def i2c_transfer(self, addr: int, write: bytes, read: int) -> bytes | None:
        """一次 I2C 事务：写 → 重复起始 → 读。器件不应答返回 None。可以在外面直接调，等价于 I2CTR。"""
        if addr not in IR_DEVICES:
            return None
        if write:
            self._dev_write(addr, write)
        data = self._dev_read(addr, write[0] if write else 0, read) if read else b""
        return bytes(data)

    def _dev_write(self, addr: int, wb: bytes) -> None:
        if not wb:
            return
        regs = self._regs.setdefault(addr, bytearray(128))
        if addr == 0x44:                        # SHT40：只认命令
            return
        if addr == 0x50:                        # 24C128：两字节地址在前
            self._e50_addr = wb[0] << 8 | wb[1]
            n = len(wb) - 2
            self.eeprom50[self._e50_addr:self._e50_addr + n] = wb[2:]
            self._e50_addr = (self._e50_addr + n) & 0x3FFF
            return
        if addr == 0x57:                        # MCP79410 内置 EEPROM：一字节地址在前
            self._regs.setdefault(addr, bytearray(128))[0] = wb[0]
            self.eeprom57[wb[0]:wb[0] + len(wb) - 1] = wb[1:]
            return
        if addr == 0x10 and wb == b"\x00":      # PAC1954 刷新
            self.pac_refreshed = True
            return
        if addr == 0x6B and wb == b"\x60\xb0":  # QMI8658 软复位
            regs[:] = bytes(128)
            return
        if addr == 0x6F and len(wb) > 1:        # MCP79410 写时间
            self._rtc_write(wb[0], wb[1:])
            return
        for i, v in enumerate(wb[1:]):
            regs[wb[0] + i] = v

    def _dev_read(self, addr: int, reg: int, n: int) -> bytes:
        env = self.env
        if addr == 0x3C:
            return bytes([0x05]) * n            # OLED 只写不读，读回恒为 05
        if addr == 0x44:                        # SHT40：6 字节 测量值 + CRC
            t = int(round((env["temp_c"] + 45) / 175 * 65535))
            h = int(round((env["humidity"] + 6) / 125 * 65535))
            raw = bytes([t >> 8, t & 0xFF]) + bytes([h >> 8, h & 0xFF])
            return raw[:2] + bytes([crc8(raw[:2])]) + raw[2:] + bytes([crc8(raw[2:])])
        if addr == 0x10:
            # PAC1954：测量值是"字寄存器"——每个地址存 2 字节（大端），顺序读时地址每 2 字节才加 1。
            # 0x03–0x06 VBUS 平均值，0x07–0x0A VBUS，0x0B–0x0E VSENSE，0x0F–0x12 VBUS 平均值（第二组），
            # 0x13–0x16 VSENSE 平均值；其余（控制、产品/厂商/版本 ID）是单字节寄存器
            cfg = self._regs.setdefault(addr, bytearray(128))

            def pac_word(a: int) -> bytes:
                if not self.pac_refreshed:                 # 没刷新过：读到 0（实测如此）
                    return b"\x00\x00"
                if 0x03 <= a <= 0x06:
                    v = env["vbus"][a - 3]
                elif 0x07 <= a <= 0x0A:
                    v = env["vbus"][a - 7]
                elif 0x0F <= a <= 0x12:
                    v = env["vbus"][a - 0x0F]
                else:
                    v = 0.0                                # 四路 VSENSE 在这块板上实测恒为 0
                r = int(round(v * 65536 / 32))
                return bytes([r >> 8, r & 0xFF])

            def pac_byte(a: int) -> int:
                return {0xFD: 0x7B, 0xFE: 0x54, 0xFF: 0x02}.get(a, cfg[a] if a < 3 else 0)

            if 0x03 <= reg <= 0x16:
                return b"".join(pac_word(a) for a in range(reg, reg + (n + 1) // 2))[:n]
            return bytes(pac_byte(a) for a in range(reg, reg + n))
        img = bytearray(self._regs.setdefault(addr, bytearray(128)))
        if addr == 0x6B:                        # QMI8658
            img[0x00] = 0x05                    # WHO_AM_I
            img[0x4D] = 0x80                    # 复位完成、校准完成
            it = int(round(env["imu_temp_c"] * 100))
            img[0x33:0x35] = bytes([it & 0xFF, it >> 8])
            raws = env["accel"] + env["gyro"]
            img[0x35:0x41] = b"".join(bytes([v & 0xFF, (v >> 8) & 0xFF]) for v in raws)
        elif addr == 0x49:                      # TCN75
            res = (img[0x01] >> 5) & 3
            raw = int(round(env["tcn75_c"] * 256)) & 0xFFFF
            if res == 0:
                raw = (raw & 0xFF00) | (0x80 if env["tcn75_c"] < 0 else 0)
            img[0x00:0x02] = bytes([raw >> 8, raw & 0xFF])
        elif addr == 0x38:                      # RPR-0521RS
            img[0x92:0x94] = b"\xe0\x0a"
            on = (img[0x41] & 0x80) != 0
            ps_on = (img[0x41] & 0x40) != 0
            for r, v in ((0x44, env["light"][2] if ps_on else 0),
                         (0x46, env["light"][0] if on else 0), (0x48, env["light"][1] if on else 0)):
                img[r] = v & 0xFF
                img[r + 1] = v >> 8
        elif addr == 0x6F:                      # MCP79410 时间寄存器
            img[0:7] = self._rtc_image()
        elif addr == 0x50:
            a = self._e50_addr
            self._e50_addr = (a + n) & 0x3FFF   # 顺序读
            return bytes(self.eeprom50[a:a + n])
        elif addr == 0x57:
            return bytes(self.eeprom57[reg:reg + n])
        return bytes(img[reg:reg + n])

    def _rtc_image(self) -> bytes:
        y, mo, d, h, mi, s = self.env["rtc"]
        return bytes([((s // 10) << 4 | s % 10) | 0x80, (mi // 10) << 4 | mi % 10, (h // 10) << 4 | h % 10,
                      1 | 0x08, (d // 10) << 4 | d % 10, (mo // 10) << 4 | mo % 10, ((y % 100) // 10) << 4 | y % 10])

    def _rtc_write(self, reg: int, data: bytes) -> None:
        y, mo, d, h, mi, s = self.env["rtc"]
        vals = [s, mi, h, 1, d, mo, y % 100]
        for i, v in enumerate(data):
            r = reg + i
            if r < 7 and r != 3:
                bcd = v & (0x7F if r == 0 else 0x3F if r == 2 else 0xFF)
                vals[r] = (bcd >> 4) * 10 + (bcd & 0x0F)
        self.env["rtc"] = (y if vals[6] == y % 100 else 2000 + vals[6], vals[5], vals[4], vals[2], vals[1], vals[0])


class LoopbackLink(Link):
    """内存里的串口：写进去的字节交给虚拟固件，应答放进读缓冲。"""

    def __init__(self, firmware: VirtualFirmware | None = None):
        self.fw = firmware if firmware is not None else VirtualFirmware()
        self._rx = bytearray()
        self._baud = DEFAULT_BAUD
        self.is_open = False

    def open(self) -> None:
        self.is_open = True

    def close(self) -> None:
        self.is_open = False
        self._rx.clear()

    def write(self, data: bytes) -> None:
        self._rx += self.fw.feed(data)

    def read_line(self, timeout: float) -> bytes | None:
        i = self._rx.find(b"\n")
        if i < 0:
            return None
        line = bytes(self._rx[:i + 1])
        del self._rx[:i + 1]
        return line

    def read(self, n: int, timeout: float) -> bytes:
        data = bytes(self._rx[:n])
        del self._rx[:n]
        return data

    def reset_input(self) -> None:
        self._rx.clear()

    def set_baud(self, baud: int) -> None:
        self._baud = baud
        self.fw.baud = baud

    @property
    def baud(self) -> int:
        return self._baud

    def describe(self) -> str:
        return f"模拟器（固件 v{FW_VERSION}，协议 {PROTO_VERSION}）"
