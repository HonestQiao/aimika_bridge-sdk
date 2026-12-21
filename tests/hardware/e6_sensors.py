#!/usr/bin/env python3
"""E6：板载传感器逐个读取（固件 v0.2.x，全部经通用 I2C 事务命令 I2CTR，从电脑上做）。

寄存器序列照官方 WXM_Demo 各驱动。目的：确认每个器件能读通、读数合理，并量出"电脑轮询"的极限，
以此决定 IMU 连续采集必须放在固件里做。

  QMI8658   0x6B  六轴 IMU      SHT40    0x44  温湿度       TCN75     0x49  温度
  RPR-0521RS 0x38 光感/接近     PAC1954  0x10  四路电压     MCP79410  0x6F  时钟（EEPROM 0x57）
  24C128    0x50  EEPROM        ADC      RA0/RA2 + 内部基准

只读为主；会写的只有：IMU 配置、温湿度触发、光感配置、EEPROM 一个字节（写前留底、测完还原）。
用法：python3 e6_sensors.py [--port ...] [--imu N]
"""
import argparse
import struct
import statistics
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, find_port, handshake  # noqa: E402


def i2c(s, addr, w=b"", rlen=0):
    """I2CTR：<addr7> <wlen> <rlen> <hex...>。成功返回 bytes，失败返回 None"""
    line = f"I2CTR {addr} {len(w)} {rlen} " + " ".join(f"{b:02X}" for b in w)
    r = cmd(s, line, timeout=1.5)[0]
    if not r.startswith("OK"):
        return None
    h = r[3:].replace(" ", "")
    return bytes.fromhex(h) if h else b""


def sht40_crc(data):
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def bcd(x):
    return (x >> 4) * 10 + (x & 0x0F)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--imu", type=int, default=100)
    a = ap.parse_args()
    b, s = handshake(a.port or find_port())
    if not s:
        print("板子不回话"); return 3
    print("HELLO:", cmd(s, "HELLO")[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    rc = 0
    ping = cmd(s, "PING")[1]

    print("\n== QMI8658 六轴 IMU（0x6B）==")
    who = i2c(s, 107, b"\x00", 1)
    rev = i2c(s, 107, b"\x01", 1)
    print(f"  WHO_AM_I=0x{who[0]:02X}（期望 05）  REVISION=0x{rev[0]:02X}")
    i2c(s, 107, b"\x60\xB0")                    # 复位
    for _ in range(20):
        time.sleep(0.005)
        st = i2c(s, 107, b"\x4D", 1)
        if st == b"\x80":
            break
    print("  复位状态:", st.hex(), "(期望 80)")
    i2c(s, 107, b"\x02\x40")                    # CTRL1：地址自增、小端
    i2c(s, 107, b"\x03\x35")                    # CTRL2：加速度 ±16g
    i2c(s, 107, b"\x04\x45")                    # CTRL3：陀螺 ±256dps
    i2c(s, 107, b"\x08\x03")                    # CTRL7：使能
    time.sleep(0.3)
    acc, gyr, tmp = [], [], []
    for _ in range(50):
        d = i2c(s, 107, b"\x35", 12)
        if d is None:
            rc = 1; print("  读失败"); break
        v = struct.unpack("<6h", d)
        acc.append(v[:3]); gyr.append(v[3:])
    if acc:
        ax, ay, az = statistics.mean(x[0] for x in acc), statistics.mean(x[1] for x in acc), statistics.mean(x[2] for x in acc)
        sx, sy, sz = (statistics.pstdev(x[i] for x in acc) for i in range(3))
        gx, gy, gz = (statistics.mean(x[i] for x in gyr) for i in range(3))
        gsd = statistics.pstdev(x[0] for x in gyr)
        norm = (ax * ax + ay * ay + az * az) ** 0.5
        print(f"  静止 50 次：加速度均值 x={ax:7.1f} y={ay:7.1f} z={az:7.1f}（±16g 量程 2048 LSB/g）  |a|={norm / 2048:.3f} g"
              f"  噪声 σ x/y/z={sx:.1f}/{sy:.1f}/{sz:.1f}")
        print(f"              陀螺均值 x={gx:6.1f} y={gy:6.1f} z={gz:6.1f}（±256dps 量程 128 LSB/dps）  噪声 σ={gsd:.1f}")
        if not (0.85 <= norm / 2048 <= 1.15):
            print("  <-- |a| 偏离 1g，板子在动还是量程换算不对？"); rc = 1
    t = i2c(s, 107, b"\x33", 2)
    traw = struct.unpack("<h", t)[0]
    print(f"  片内温度 {traw / 100:.2f} °C")
    # 电脑轮询极限
    t0 = time.perf_counter()
    n = 0
    for _ in range(a.imu):
        if i2c(s, 107, b"\x35", 12) is not None:
            n += 1
    dt = time.perf_counter() - t0
    print(f"  电脑轮询：{n}/{a.imu} 次成功，{n / dt:.1f} 次/秒（每次 {dt / max(n, 1) * 1000:.2f}ms，PING 往返 {ping:.2f}ms）")

    print("\n== SHT40 温湿度（0x44）==")
    i2c(s, 68, b"\x94"); time.sleep(0.002)
    ok = 0
    for _ in range(5):
        i2c(s, 68, b"\xFD"); time.sleep(0.012)
        d = i2c(s, 68, b"", 6)
        if d and len(d) == 6 and sht40_crc(d[0:2]) == d[2] and sht40_crc(d[3:5]) == d[5]:
            ok += 1
            trh = struct.unpack(">2H", d[0:2] + d[3:5])
            if ok == 1:
                print(f"  温度 {-45 + 175 * trh[0] / 65535:.2f} °C   湿度 {-6 + 125 * trh[1] / 65535:.2f} %RH")
        time.sleep(0.02)
    print(f"  5 次 CRC 校验通过 {ok}/5")
    if ok < 5:
        rc = 1

    print("\n== TCN75 温度（0x49）==")
    d = i2c(s, 73, b"\x00", 2)
    raw9 = struct.unpack(">h", d)[0] >> 7
    print(f"  寄存器 {d.hex()} → {raw9} °C（9 位，默认分辨率；官方即按此读）")
    cfg = i2c(s, 73, b"\x01", 1)
    print(f"  配置寄存器 0x{cfg[0]:02X}")
    i2c(s, 73, b"\x01\x60")                     # 12 位分辨率
    time.sleep(0.04)
    d = i2c(s, 73, b"\x00", 2)
    print(f"  改 12 位后 {d.hex()} → {struct.unpack('>h', d)[0] / 256:.3f} °C")

    print("\n== RPR-0521RS 光感 / 接近（0x38）==")
    mid = i2c(s, 56, b"\x92", 1)
    print(f"  MANUFACT_ID=0x{mid[0]:02X}（期望 E0）")
    i2c(s, 56, b"\x40\x00"); time.sleep(0.005)
    i2c(s, 56, b"\x41\xC9\x02")                 # ALS+PS 使能，ALS 400ms/PS 100ms，增益 ×1，LED 100mA
    i2c(s, 56, b"\x43\x01")
    time.sleep(0.6)
    for i in range(3):
        d = i2c(s, 56, b"\x44", 6)
        ps, a0, a1 = struct.unpack("<HHH", d[0:2] + d[2:4] + d[4:6])
        print(f"  接近 PS={ps:4d}   光感 DATA0={a0:5d} DATA1={a1:5d}")
        time.sleep(0.3)

    print("\n== PAC1954 四路电压（0x10）==")
    pid = i2c(s, 16, b"\xFE", 1)
    print(f"  PROD_ID=0x{pid[0]:02X}" + ("（PAC1954）" if pid == b"\x59" else "（不是 0x59？）"))
    i2c(s, 16, b"\x00"); time.sleep(0.005)
    d = i2c(s, 16, b"\x07", 8)
    vs = struct.unpack(">4H", d)
    print("  VBUS 1–4: " + "  ".join(f"{v * 32000 / 65536 / 1000:.3f}V" for v in vs))
    for i in range(4):
        r = i2c(s, 16, bytes([0x07 + 2 * i]), 2)
        print(f"    通道 {i + 1} 单读: {struct.unpack('>H', r)[0] * 32000 / 65536 / 1000:.3f}V", end="")
    print()

    print("\n== MCP79410 时钟（0x6F）==")
    d = i2c(s, 111, b"\x00", 7)
    sec, mn, hr, day, date, mon, yr = d
    osc = "在走" if day & 0x20 else "停着"
    print(f"  {bcd(yr):02d}-{bcd(mon):02d}-{bcd(date):02d} 周{day & 7} {bcd(hr):02d}:{bcd(mn):02d}:{bcd(sec):02d}"
          f"   振荡器{osc}  VBATEN={bool(day & 0x08)}  掉电标志={bool(day & 0x10)}  ST={bool(sec & 0x80)}")
    time.sleep(1.05)
    d2 = i2c(s, 111, b"\x00", 1)
    print(f"  1 秒后再读秒寄存器：{bcd(sec):02d} → {bcd(d2[0]):02d}" + ("（在走）" if bcd(d2[0]) != bcd(sec) else "（没变）"))

    print("\n== EEPROM（24C128 0x50；MCP79410 内置 0x57）==")
    for name, addr, hi in (("24C128", 80, 0x3FF0), ("MCP79410 EEPROM", 87, 0x0060)):
        ab = hi.to_bytes(2, "big")
        orig = i2c(s, addr, ab, 1)
        i2c(s, addr, ab + b"\xA5"); time.sleep(0.006)
        back = i2c(s, addr, ab, 1)
        i2c(s, addr, ab + orig); time.sleep(0.006)
        rest = i2c(s, addr, ab, 1)
        good = back == b"\xA5" and rest == orig
        print(f"  {name:16s} 地址 0x{hi:04X}: 原值 {orig.hex()} → 写 A5 读回 {back.hex()} → 还原读回 {rest.hex()}  {'OK' if good else '失败!'}")
        if not good:
            rc = 1

    print("\n== ADC ==")
    for ch, nm in ((0, "RA0/AN0(J1)"), (2, "RA2/AN2"), (61, "片内温度"), (63, "基准 1.024V"), (62, "基准 2.048V")):
        xs = [int(cmd(s, f"ADC {ch}")[0].split()[1]) for _ in range(8)]
        print(f"  {nm:14s} {statistics.median(xs):6.0f}（{min(xs)}–{max(xs)}）")
    print("\nKEYS:", cmd(s, "KEYS")[0], " I2CSCAN:", cmd(s, "I2CSCAN", timeout=2.0)[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    s.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
