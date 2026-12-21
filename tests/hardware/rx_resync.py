#!/usr/bin/env python3
"""串口故障恢复（固件 v0.2.8 起）：数据出错后固件应进入重同步——丢掉在路上的字节，
线路安静 30ms 后回一条错误，之后一切照常。

  ① 460800 八页流水推送（数据进得比 OLED 刷得快 → 环形缓冲溢出）
  ② IRQOFF 期间灌字节（硬件溢出）
  ③ 错波特率乱码（帧错误；没有载荷和半行时固件不应回任何东西）
  ④ 载荷中途帧错误
用法：python3 rx_resync.py [--port ...]
"""
import argparse
import sys
import time

import serial

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, counters, find_port, handshake, open_port  # noqa: E402


def drain(s, quiet=0.2):
    s.timeout = quiet
    out = b""
    while True:
        d = s.read(4096)
        if not d:
            return out
        out += d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    a = ap.parse_args()
    port = a.port or find_port()
    b, s = handshake(port)
    if not s:
        print("板子不回话"); return 3
    print("HELLO:", cmd(s, "HELLO")[0])
    rc = 0

    print("\n== ① 460800 八页流水（应溢出 → 一条 ERR 5 rx fault → 恢复）==")
    cmd(s, "OLEDINIT", timeout=2.0)
    c0 = counters(s)
    cmd(s, "BAUD 460800"); s.close(); time.sleep(0.15); s = open_port(port, 460800, timeout=1.0)
    s.reset_input_buffer()
    for p in range(8):
        s.write(b"OLEDPAGE %d *128\n" % p + b"\xA5" * 128)
    time.sleep(0.25)
    out = drain(s, 0.2)
    lines = [x for x in out.decode(errors="replace").split("\r\n") if x]
    c1 = counters(s)
    errs = [x for x in lines if not x.startswith("OK")]
    print("  响应:", lines[:12])
    print(f"  计数差: ovr +{c1['ovr'] - c0['ovr']} pdrop +{c1['pdrop'] - c0['pdrop']} ldrop +{c1['ldrop'] - c0['ldrop']}")
    print(f"  非正常行: {errs}")
    ok = [x for x in lines if x == "OK"]
    print(f"  {len(ok)} 个 OK + 错误行 {len(errs)} 条；之后 PING:", cmd(s, "PING")[0])
    if not any("rx fault" in x for x in errs):
        print("  !! 没有看到 rx fault"); rc = 1
    if len(errs) > 2:
        print("  !! 错误行过多"); rc = 1
    cmd(s, "BAUD 115200"); s.close(); time.sleep(0.15); s = open_port(port, 115200, timeout=1.0)

    print("\n== ② IRQOFF 120ms 期间灌 900 字节 ==")
    s.reset_input_buffer()
    s.write(b"IRQOFF 120\n"); s.readline()
    s.write(b"\x5A" * 900); s.flush()
    time.sleep(0.3)
    out = drain(s, 0.2)
    lines = [x for x in out.decode(errors="replace").split("\r\n") if x]
    print("  响应:", lines[:6])
    c2 = counters(s)
    print(f"  ovr +{c2['ovr'] - c1['ovr']} ferr +{c2['ferr'] - c1['ferr']}；之后 PING:", cmd(s, "PING")[0], " RXCOUNT 响应正常:", c2["total"] >= 0)

    print("\n== ③ 错波特率乱码（不应有残留的半行影响后续）==")
    s.close()
    s2 = serial.Serial(port, 19200, timeout=0.5, write_timeout=5)
    s2.write(b"\x00\xffU\x55\xaaP\x80PING\x7f\n" * 5)
    time.sleep(0.2)
    s2.reset_input_buffer()
    n = len(s2.read(4096))
    s2.close()
    b, s = handshake(port)
    c3 = counters(s)
    print(f"  乱码期间固件回的字节数: {n}（越少越好）  ferr +{c3['ferr'] - c2['ferr']} ovr +{c3['ovr'] - c2['ovr']}")
    print("  握手:", b, cmd(s, "HELLO")[0][:40])

    print("\n== ④ 载荷中途帧错误 ==")
    s.reset_input_buffer()
    s.write(b"SRAMW 8192 *200\n" + b"\x11" * 100)
    time.sleep(0.01)
    s.close()
    s2 = serial.Serial(port, 57600, timeout=0.5, write_timeout=5)
    s2.write(b"\x00" * 20)                     # 错波特率 → 帧错误
    time.sleep(0.3)
    s2.reset_input_buffer(); s2.read(4096)
    s2.close()
    b, s = handshake(port)
    c4 = counters(s)
    print(f"  pdrop +{c4['pdrop'] - c3['pdrop']}（载荷应被放弃）  ferr +{c4['ferr'] - c3['ferr']}")
    s.reset_input_buffer(); s.write(b"SRAMR 8192 16\n"); d = s.read(16)
    print("  SRAM 8192 处前 16 字节:", d.hex(), "（前 100 字节已写入 0x11，属正常）")
    print("  PING:", cmd(s, "PING")[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    s.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
