#!/usr/bin/env python3
"""E1：aimika_bridge 双向串口实测。

测什么：
  1. 握手：在候选波特率里找到能回话的那一档
  2. BAUD 逐档切换：9600 → 460800，每档测：
     a. PING 往返延迟
     b. 板 → 电脑：DUMP n 字节，校验内容并算吞吐
     c. 电脑 → 板：原始字节灌入（RXCOUNT 核对计数与溢出）
     d. 逐行 ECHO（校验每条回显，算命令吞吐）
  溢出/帧错/丢弃均取每项测试前后的差值。

用法：python3 e1_serial.py [--port /dev/cu.xxx] [--dump 20000] [--pings 100] [--lines 200]
"""
import argparse
import statistics
import sys
import time

import serial
from serial.tools import list_ports

VID, PID = 0x04D8, 0x00DD
BAUDS = [9600, 19200, 38400, 57600, 115200, 230400, 460800]
COUNTERS = ("ovr", "ferr", "tdrop", "ldrop")


def find_port():
    for p in list_ports.comports():
        if p.vid == VID and p.pid == PID:
            return p.device
    return None


def open_port(port, baud, timeout=1.0):
    """独占打开。别的程序正开着这个口时直接报错退出——两个程序同时读同一个口会互相抢字节。"""
    try:
        s = serial.Serial(port, baud, timeout=timeout, write_timeout=20.0, exclusive=True)
    except serial.SerialException as e:
        raise SystemExit(f"串口 {port} 打不开，或者正被别的程序占用（{e}）。同一时刻只能有一个程序连板子")
    s.reset_input_buffer()
    return s


def cmd(s, line, timeout=None):
    """发一行命令，读一行响应。返回 (响应文本, 毫秒)。超时返回 ('', ms)。"""
    if timeout is not None:
        s.timeout = timeout
    s.reset_input_buffer()
    t0 = time.perf_counter()
    s.write((line + "\n").encode())
    r = s.readline()
    t1 = time.perf_counter()
    return r.decode(errors="replace").strip(), (t1 - t0) * 1000.0


def ping_ok(s, timeout=0.6):
    """稳健握手：先发换行冲掉固件行缓冲里残留的半行，再 PING。

    用错波特率发过的字节会在固件里留下一串没有换行的乱码，直接发 PING 会被
    接在乱码后面而回 ERR 1 unknown。"""
    s.timeout = timeout
    s.reset_input_buffer()
    s.write(b"\n")
    time.sleep(0.05)
    s.reset_input_buffer()
    s.write(b"PING\n")
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        r = s.readline()
        if r.startswith(b"OK PONG"):
            return r.decode(errors="replace").strip()
        if not r:
            break
    return ""


def handshake(port):
    """在候选波特率里找到固件。返回 (波特率, 已打开的串口)。
    烧录之后串口节点会重新枚举，刚烧完的那一两秒可能打不开（例如：
    七档全部报 "Attempting to use a port that is not open"，隔几秒重跑就好）。所以扫两遍，中间歇一下；
    没给串口名就每一遍重新找。"""
    for sweep in range(2):
        p = port or find_port()
        for b in [115200] + [x for x in BAUDS if x != 115200]:
            if p is None:
                break
            try:
                s = open_port(p, b, timeout=0.6)
                r = ping_ok(s, timeout=0.6)
                if r:
                    return b, s
                s.close()
            except serial.SerialException as e:
                if sweep:
                    print(f"  {b}: 打开失败 {e}")
        if sweep == 0:
            time.sleep(1.5)
    return None, None


def counters(s):
    """读 RXCOUNT，返回 {'total': n, 'ovr': n, 'ferr': n, 'tdrop': n, 'ldrop': n, 'pdrop': n}。
    先补一个换行冲掉残行，再读；拿不到 OK 行再试一次。"""
    d = {"total": -1}
    for _ in range(2):
        s.reset_input_buffer()
        s.write(b"\nRXCOUNT\n")
        r = s.readline().decode(errors="replace").strip()
        while r and not r.startswith("OK") and not r.startswith("ERR 1"):
            r = s.readline().decode(errors="replace").strip()
        if r.startswith("OK"):
            break
    if r.startswith("OK ") and len(r.split()) > 1:
        d["total"] = int(r.split()[1])
    for tok in r.split():
        if "=" in tok:
            k, v = tok.split("=")
            d[k] = int(v)
    return d


def delta(a, b, keys=COUNTERS):
    return " ".join(f"{k}+{b[k] - a[k]}" for k in keys)


def latency_stats(s, n):
    xs, bad = [], 0
    for _ in range(n):
        r, ms = cmd(s, "PING", timeout=1.0)
        if r.startswith("OK PONG"):
            xs.append(ms)
        else:
            bad += 1
    if not xs:
        return None, bad
    xs.sort()
    return (xs[0], statistics.median(xs), xs[-1]), bad


def dump_test(s, n):
    """板 → 电脑。返回 (收到字节数, 是否全对, 首个错位, KB/s, 计数差字符串)。"""
    c0 = counters(s)
    s.timeout = 20.0
    s.reset_input_buffer()
    s.write(f"DUMP {n}\n".encode())
    t0 = time.perf_counter()
    buf = bytearray()
    while len(buf) < n:
        chunk = s.read(n - len(buf))
        if not chunk:
            break
        buf += chunk
    t1 = time.perf_counter()
    ok = len(buf) == n and all(buf[i] == (i & 0xFF) for i in range(n))
    first_bad = next((i for i in range(len(buf)) if buf[i] != (i & 0xFF)), None)
    c1 = counters(s)
    return len(buf), ok, first_bad, len(buf) / (t1 - t0) / 1000.0, delta(c0, c1)


def raw_flood_test(s, nbytes):
    """电脑 → 板：灌 nbytes 个无命令含义的字节再补一个换行，核对 rx_total。"""
    c0 = counters(s)
    try:
        s.write(b"x" * nbytes + b"\n")
        s.flush()
    except serial.SerialTimeoutException:
        return "write-timeout", "", ""
    time.sleep(0.2)
    r = s.readline().decode(errors="replace").strip()   # 固件对这行回 ERR 1 unknown
    c1 = counters(s)
    # 灌入 nbytes + 换行 1 字节，加两条 RXCOUNT 命令各 8 字节
    expect = c0["total"] + nbytes + 1 + 8
    return c1["total"] - expect, r, delta(c0, c1)


def echo_lines_test(s, nlines, payload=16):
    c0 = counters(s)
    bad = 0
    t0 = time.perf_counter()
    for i in range(nlines):
        tag = f"{i:06d}".encode() + bytes([65 + (i % 26)]) * (payload - 6)
        s.write(b"ECHO " + tag + b"\n")
        r = s.readline().strip()
        if r != b"OK " + tag:
            bad += 1
    t1 = time.perf_counter()
    c1 = counters(s)
    return bad, nlines / (t1 - t0), delta(c0, c1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--dump", type=int, default=20000)
    ap.add_argument("--pings", type=int, default=100)
    ap.add_argument("--lines", type=int, default=200)
    ap.add_argument("--flood", type=int, default=16384)
    ap.add_argument("--stop-at", type=int, default=460800, help="测到哪一档为止")
    a = ap.parse_args()

    port = a.port or find_port()
    if not port:
        print("没有找到 MCP2221（VID 04D8 / PID 00DD）串口")
        return 2
    print(f"串口: {port}")

    b, s = handshake(port)
    if not s:
        print("各档波特率下板子都不回话。可能原因：SW2 在下位（编码器）、固件未运行、SNAP 占着复位。")
        return 3
    print(f"握手成功，当前波特率 {b}")
    print("HELLO:", cmd(s, "HELLO")[0])
    print("PINS :", cmd(s, "PINS")[0])

    rc = 0
    for rate in BAUDS:
        r, _ = cmd(s, f"BAUD {rate}")
        if not r.startswith("OK"):
            print(f"[{rate}] BAUD 命令失败: {r!r}")
            rc = 1
            break
        time.sleep(0.15)
        s.close()
        s = open_port(port, rate)
        st, bad = latency_stats(s, a.pings)
        if st is None:
            print(f"[{rate}] 切换后不回话（{bad} 次 PING 无响应）")
            rc = 1
            break
        # 低速档把数据量缩到约 1 秒的线上传输量（波特率/10 ≈ 字节每秒）
        dump_n = min(a.dump, max(2000, rate // 10))
        flood_n = min(a.flood, max(1024, rate // 10))
        got, ok, fb, kbps, d1 = dump_test(s, dump_n)
        miss, fr, d2 = raw_flood_test(s, flood_n)
        ebad, lps, d3 = echo_lines_test(s, a.lines)
        print(
            f"[{rate:>6}] PING {st[0]:.2f}/{st[1]:.2f}/{st[2]:.2f} ms（{a.pings - bad}/{a.pings}）| "
            f"板→电脑 DUMP {got}/{dump_n} {'OK' if ok else f'BAD@{fb}'} {kbps:.1f} KB/s [{d1}] | "
            f"电脑→板 灌 {flood_n}B 差 {miss} [{d2}] | "
            f"ECHO {a.lines - ebad}/{a.lines} {lps:.0f} 行/秒 [{d3}]"
        )
        if rate >= a.stop_at:
            break

    # 收尾：切回 115200
    try:
        r, _ = cmd(s, "BAUD 115200")
        s.close()
        s = open_port(port, 115200)
        print("收尾 PING:", ping_ok(s))
        s.close()
    except Exception as e:  # noqa: BLE001
        print("收尾时出错:", e)
    return rc


if __name__ == "__main__":
    sys.exit(main())
