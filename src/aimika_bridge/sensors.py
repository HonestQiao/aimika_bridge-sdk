"""板载传感器：温湿度 SHT40、温度 TCN75、光感/接近 RPR-0521RS、六轴 QMI8658、电源电压 PAC1954、
时钟 MCP79410、EEPROM 24C128、ADC。全部经固件的 I2CTR 命令做，寄存器序列照官方 WXM_Demo 驱动，
换算系数已在板子上实测核对。"""

from __future__ import annotations

import datetime as dt
import statistics
import time

ADDR = {"sht40": 0x44, "tcn75": 0x49, "light": 0x38, "imu": 0x6B, "power": 0x10, "rtc": 0x6F, "eeprom": 0x50}


def _crc8(data: bytes) -> int:
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def _s16(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


class SensorError(Exception):
    """传感器读不出来（器件没应答、校验不对）。"""


class Sht40:
    """温湿度。T = −45 + 175·raw/65535 °C，RH = −6 + 125·raw/65535 %。"""

    def __init__(self, board):
        self._b = board

    def reset(self) -> None:
        self._b.i2c_xfer(ADDR["sht40"], b"\x94")
        time.sleep(0.002)

    def read(self, retries: int = 3) -> tuple[float, float]:
        """返回 (温度 °C, 湿度 %)。高精度测量约 10ms；CRC 不对就重读。"""
        for _ in range(retries):
            self._b.i2c_xfer(ADDR["sht40"], b"\xfd")          # 测量命令（高精度）
            time.sleep(0.010)
            r = self._b.i2c_xfer(ADDR["sht40"], b"", 6)
            if len(r) == 6 and _crc8(r[0:2]) == r[2] and _crc8(r[3:5]) == r[5]:
                t = -45 + 175 * ((r[0] << 8) | r[1]) / 65535
                h = -6 + 125 * ((r[3] << 8) | r[4]) / 65535
                return round(t, 2), round(h, 1)
            time.sleep(0.002)
        raise SensorError("SHT40 读数校验不对")


class Tcn75:
    """板温。12 位分辨率，(int16)/256 °C。"""

    def __init__(self, board):
        self._b = board
        self._ready = False

    def setup(self) -> None:
        self._b.i2c_xfer(ADDR["tcn75"], b"\x01\x60")          # 配置寄存器：12 位
        self._ready = True

    def read(self) -> float:
        if not self._ready:
            self.setup()
            time.sleep(0.04)                                  # 第一次转换
        r = self._b.i2c_xfer(ADDR["tcn75"], b"\x00", 2)
        return round(_s16((r[0] << 8) | r[1]) / 256, 2)


class Light:
    """RPR-0521RS：环境光两路原始计数（可见+红外 / 红外）和接近检测。
    厂家没有给"计数 → 勒克斯"的换算，这里只给原始值；亮度的粗略概念用 data0 就够。
    只能用 400ms 量程：100ms 量程（0x41←0x09）读数会冻结。"""

    def __init__(self, board):
        self._b = board
        self._on = False

    def setup(self, led_ma: int = 100) -> None:
        """开环境光 + 接近检测。led_ma：接近检测红外 LED 电流 25/50/100/200。"""
        cur = {25: 0, 50: 1, 100: 2, 200: 3}[led_ma]
        a = ADDR["light"]
        self._b.i2c_xfer(a, b"\x40\x00")                      # 先关掉
        self._b.i2c_xfer(a, bytes([0x41, 0xC9, 0x02 | cur]))  # ALS 400ms + PS 100ms；接着写 0x42
        self._b.i2c_xfer(a, bytes([0x41, 0xC9]))              # 再写一次 0x41，0x42 的新值才生效
        self._b.i2c_xfer(a, b"\x43\x01")
        self._on = True
        time.sleep(0.5)                                       # 等第一次测量

    def read(self) -> dict[str, int]:
        """{"data0": 可见+红外, "data1": 红外, "prox": 接近检测}。没 setup 过就先 setup。"""
        if not self._on:
            self.setup()
        a = ADDR["light"]
        p = self._b.i2c_xfer(a, b"\x44", 2)
        d = self._b.i2c_xfer(a, b"\x46", 4)
        return {"data0": d[0] | (d[1] << 8), "data1": d[2] | (d[3] << 8), "prox": p[0] | (p[1] << 8) & 0x0F00}

    def close(self) -> None:
        """关掉测量（红外 LED 不再打脉冲）。"""
        self._b.i2c_xfer(ADDR["light"], b"\x41\x00")
        self._on = False


class Imu:
    """QMI8658：加速度 ±16g（2048 LSB/g）、陀螺 ±256dps（128 LSB/dps）。陀螺零偏偏大，用之前先 calibrate()。"""

    def __init__(self, board):
        self._b = board
        self._ready = False
        self._bias = (0.0, 0.0, 0.0)

    def setup(self) -> None:
        a = ADDR["imu"]
        if self._b.i2c_xfer(a, b"\x00", 1) != b"\x05":
            raise SensorError("QMI8658 没应答（WHO_AM_I 不是 0x05）")
        self._b.i2c_xfer(a, b"\x60\xb0")                      # 软复位
        for _ in range(20):
            if self._b.i2c_xfer(a, b"\x4d", 1)[0] & 0x80:     # 校准完成
                break
            time.sleep(0.01)
        self._b.i2c_xfer(a, b"\x02\x40")                      # CTRL1：小端、地址自增
        self._b.i2c_xfer(a, b"\x03\x35")                      # CTRL2：加速度 ±16g
        self._b.i2c_xfer(a, b"\x04\x45")                      # CTRL3：陀螺 ±256dps
        self._b.i2c_xfer(a, b"\x08\x03")                      # CTRL7：加速度 + 陀螺都开
        self._ready = True
        time.sleep(0.3)                                       # 陀螺启动要 150ms 以上

    def read(self) -> dict[str, dict[str, float]]:
        """{"accel": {"x","y","z"} 单位 g，"gyro": {"x","y","z"} 单位 °/s（已减零偏）}。"""
        if not self._ready:
            self.setup()
        r = self._b.i2c_xfer(ADDR["imu"], b"\x35", 12)
        v = [_s16(r[i] | (r[i + 1] << 8)) for i in range(0, 12, 2)]
        bx, by, bz = self._bias
        return {"accel": {"x": v[0] / 2048, "y": v[1] / 2048, "z": v[2] / 2048},
                "gyro": {"x": v[3] / 128 - bx, "y": v[4] / 128 - by, "z": v[5] / 128 - bz}}

    def calibrate(self, samples: int = 100) -> tuple[float, float, float]:
        """板子静置时取平均当陀螺零偏。返回零偏 (°/s)。"""
        gx, gy, gz = [], [], []
        for _ in range(samples):
            g = self.read()["gyro"]
            gx.append(g["x"]); gy.append(g["y"]); gz.append(g["z"])
            time.sleep(0.002)
        self._bias = (round(statistics.mean(gx), 3), round(statistics.mean(gy), 3), round(statistics.mean(gz), 3))
        return self._bias

    def temperature(self) -> float:
        """芯片内部温度（raw/100）。读数偏高约 30°C，只能看相对变化。"""
        if not self._ready:
            self.setup()
        r = self._b.i2c_xfer(ADDR["imu"], b"\x33", 2)
        return round(_s16(r[0] | (r[1] << 8)) / 100, 2)


class Power:
    """PAC1954：四路电源电压。每次读之前要先刷新，否则读到 0。"""

    def __init__(self, board):
        self._b = board

    def refresh(self) -> None:
        self._b.i2c_xfer(ADDR["power"], b"\x00")
        time.sleep(0.005)

    def volts(self) -> list[float]:
        """VBUS1–4（V）。"""
        self.refresh()
        r = self._b.i2c_xfer(ADDR["power"], b"\x07", 8)
        return [round(((r[i] << 8) | r[i + 1]) * 32 / 65536, 4) for i in range(0, 8, 2)]

    def sense_volts(self) -> list[float]:
        """四路分流电压（V，双极性，3.05µV/LSB）。"""
        self.refresh()
        r = self._b.i2c_xfer(ADDR["power"], b"\x0b", 8)
        return [round(_s16((r[i] << 8) | r[i + 1]) * 3.05e-6, 7) for i in range(0, 8, 2)]

    def id(self) -> dict[str, int]:
        """产品 ID 0x7B（PAC1954-1）、厂商 ID 0x54（Microchip）、版本。"""
        r = self._b.i2c_xfer(ADDR["power"], b"\xfd", 3)
        return {"product": r[0], "vendor": r[1], "version": r[2]}


class Rtc:
    """MCP79410 时钟。时间存在板子的纽扣电池里，掉电也走。"""

    def __init__(self, board):
        self._b = board

    def now(self) -> dt.datetime:
        r = self._b.i2c_xfer(ADDR["rtc"], b"\x00", 7)
        return dt.datetime(2000 + _bcd(r[6]), _bcd(r[5] & 0x1F), _bcd(r[4]), _bcd(r[2] & 0x3F),
                           _bcd(r[1]), _bcd(r[0] & 0x7F), 0)

    def set(self, when: dt.datetime | None = None) -> dt.datetime:
        """对时。不给时间就用电脑的当前时间。"""
        when = when or dt.datetime.now()
        self._b.i2c_xfer(ADDR["rtc"], bytes([0x00, _to_bcd(when.second) | 0x80,   # ST：启动振荡器
                                             _to_bcd(when.minute), _to_bcd(when.hour),
                                             when.isoweekday() | 0x08,                # 星期 + VBATEN
                                             _to_bcd(when.day), _to_bcd(when.month), _to_bcd(when.year % 100)]))
        return when


def _bcd(v: int) -> int:
    return (v >> 4) * 10 + (v & 0x0F)


def _to_bcd(v: int) -> int:
    return ((v // 10) << 4) | (v % 10)


class Eeprom:
    """24C128：16KB，掉电保持。地址两字节。"""

    def __init__(self, board, size: int = 16 * 1024, addr_width: int = 2):
        self._b = board
        self.size = size
        self._aw = addr_width

    def _addr(self, a: int) -> bytes:
        return bytes([a >> 8, a & 0xFF]) if self._aw == 2 else bytes([a & 0xFF])

    def read(self, addr: int, n: int) -> bytes:
        if n < 0 or addr < 0 or addr + n > self.size:
            raise ValueError("EEPROM 地址超出范围")
        out = bytearray()
        while n:
            k = min(n, 32)
            out += self._b.i2c_xfer(ADDR["eeprom"], self._addr(addr), k)
            addr += k
            n -= k
        return bytes(out)

    def write(self, addr: int, data: bytes) -> None:
        """分小段写，每段写完等 6ms（芯片写周期约 5ms）。一页 64 字节不能跨页；I2CTR 一条最多写 16 字节，
        其中 2 个是地址，所以一段最多 14 字节。"""
        if addr < 0 or addr + len(data) > self.size:
            raise ValueError("EEPROM 地址超出范围")
        i = 0
        while i < len(data):
            page_left = 64 - (addr + i) % 64                 # 24C128 一页 64 字节，不能跨页写
            k = min(16 - self._aw, len(data) - i, page_left)
            self._b.i2c_xfer(ADDR["eeprom"], self._addr(addr + i) + data[i:i + k])
            time.sleep(0.006)
            i += k


class Adc:
    """片上 ADC（10 位）。通道：0 = RA0（J1 输入）、2 = RA2（空闲脚）、60 = VSS、61 = 片内温度指示器、
    62/63 = 内部基准 2.048V / 1.024V（读数 = 1024×Vref/VDD，可反推 VDD）。"""

    def __init__(self, board):
        self._b = board

    def read(self, channel: int) -> int:
        """原始读数 0–1023。"""
        return self._b.adc(channel)

    def vdd(self) -> float:
        """用 2.048V 内部基准反推供电电压（V）。"""
        v = self.read(62)
        return round(1024 * 2.048 / v, 4) if v else 0.0

    def volts(self, channel: int) -> float:
        """通道电压（V）。"""
        return round(self.read(channel) * self.vdd() / 1024, 4)


def read_all(board, imu_samples: int = 10) -> dict:
    """把不用配置的传感器都读一遍（给 `aimika_bridge sensors` 用）。光感要先 setup，不在这里做。"""
    sht = Sht40(board)
    t, h = sht.read()
    imu = Imu(board)
    acc = [imu.read()["accel"] for _ in range(imu_samples)]
    return {
        "sht40": {"temp_c": t, "humidity": h},
        "tcn75": {"temp_c": Tcn75(board).read()},
        "imu": {"accel": {k: round(statistics.mean(a[k] for a in acc), 4) for k in "xyz"},
                "gyro": imu.read()["gyro"], "temp_c": imu.temperature()},
        "power": {"vbus": Power(board).volts()},
        "rtc": {"now": Rtc(board).now().isoformat()},
        "adc": {"ch0": Adc(board).read(0), "ch2": Adc(board).read(2), "vdd": Adc(board).vdd()},
    }
