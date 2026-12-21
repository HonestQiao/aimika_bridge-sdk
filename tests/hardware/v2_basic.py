#!/usr/bin/env python3
"""固件 v0.2 基础探测：RX 脚取证、TMR1、ADC（含内部基准）、I2C 事务、SRAM 读写、超时机制、计数器、复位信息。

用法：python3 v2_basic.py [--port /dev/cu.xxx]
"""
import argparse
import statistics
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, counters, find_port, handshake, open_port  # noqa: E402

fails = 0


def check(name, cond, detail=""):
    """判定并打印；退出码取决于有没有失败项。
    （此前只打印不判定：I2C 段的地址写成了十六进制，固件只认十进制，
    三行从 12-19 起就一直报 ERR 2，却没人发现。）"""
    global fails
    fails += 0 if cond else 1
    print(f"  [{'OK' if cond else '失败'}] {name}  {detail}")


def read_exact(s, n, timeout=5.0):
    s.timeout = timeout
    buf = bytearray()
    while len(buf) < n:
        c = s.read(n - len(buf))
        if not c:
            break
        buf += c
    return bytes(buf)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    a = ap.parse_args()

    port = a.port or find_port()
    b, s = handshake(port)
    if not s:
        print("板子不回话")
        return 3
    hello = cmd(s, "HELLO", timeout=1.0)[0]
    print("HELLO :", hello)
    print("RST   :", cmd(s, "RSTINFO")[0])
    check("固件 1.0.x、协议 1", "fw=1.0." in hello and "proto=1" in hello, hello[:44])

    print("\n== RX 脚取证 ==")
    for i in range(5):
        print(f"  RXLINE #{i}:", cmd(s, "RXLINE")[0], "| PINS:", cmd(s, "PINS")[0])
        time.sleep(0.2)

    print("\n== TMR1（10ms 应为 20000 + 中断开销）==")
    tmr = [cmd(s, "TMR1")[0] for _ in range(3)]
    print("  ", tmr)
    check("TMR1 10ms ≈ 20000 + 中断开销", all(r.startswith("OK d=") and 20000 <= int(r.split("=")[1]) <= 21200 for r in tmr), " ".join(tmr))

    print("\n== ADC ==")
    names = {0: "RA0/AN0(J1)", 2: "RA2/AN2(空闲)", 60: "VSS", 61: "片内温度", 63: "FVR 1.024V", 62: "FVR 2.048V"}
    fvr = {}
    med = {}
    bad_all = 0
    for ch in (0, 2, 60, 61, 63, 62):
        xs = []
        for _ in range(20):
            r = cmd(s, f"ADC {ch}")[0]
            xs.append(int(r.split()[1]) if r.startswith("OK ") else -1)
        bad = xs.count(-1)
        good = [x for x in xs if x >= 0]
        if good:
            print(f"  ch{ch:<2} {names[ch]:<14} min/中位/max = {min(good)}/{statistics.median(good)}/{max(good)}  异常响应 {bad}")
        else:
            print(f"  ch{ch:<2} {names[ch]:<14} 全部异常响应: {xs[:3]}")
        if good:
            med[ch] = statistics.median(good)
        bad_all += bad
        if ch in (62, 63) and good:
            fvr[ch] = med[ch]
    for ch, vref in ((63, 1.024), (62, 2.048)):
        if ch in fvr and fvr[ch] > 0:
            print(f"  由 FVR {vref}V 读数 {fvr[ch]:.0f} 反推 VDD = {1024 * vref / fvr[ch]:.3f} V")
    check("ADC：没有异常响应", bad_all == 0, f"异常 {bad_all} 次")
    check("ADC：VSS 读 0", med.get(60) == 0, med.get(60))
    check("ADC：内部基准 1.024V 读 320、2.048V 读 640（严格 2 倍）",
          med.get(63) is not None and med.get(62) is not None and 318 <= med[63] <= 322 and 636 <= med[62] <= 644,
          f"{med.get(63)} / {med.get(62)}")
    check("ADC：反推 VDD 3.25–3.30V", 63 in fvr and 3.25 <= 1024 * 1.024 / fvr[63] <= 3.30, f"{1024 * 1.024 / fvr[63]:.3f}V" if 63 in fvr else "")

    print("\n== I2C 事务 ==")
    # I2CTR <addr7 十进制> <wlen> <rlen> <空格分隔的十六进制数据字节>；应答是空格分隔的十六进制
    r = cmd(s, "I2CTR 107 1 1 00")[0]                      # QMI8658(0x6B) WHO_AM_I
    check("QMI8658 WHO_AM_I = 05", r == "OK 05", r)
    r = cmd(s, "I2CTR 73 1 2 00")[0]                       # TCN75(0x49) 温度寄存器
    tcn = int(r[3:].replace(" ", ""), 16) / 256 if r.startswith("OK ") and len(r[3:].replace(" ", "")) == 4 else None
    check("TCN75 温度读得到且合理", tcn is not None and 0 < tcn < 60, f"{r} → {tcn:.2f}°C" if tcn is not None else r)
    r = cmd(s, "I2CTR 32 1 1 00", timeout=1.0)[0]          # 0x20：板上没有这个器件
    check("不存在的器件报 ERR 3", r.startswith("ERR 3"), r)
    scan = cmd(s, "I2CSCAN", timeout=2.0)[0]
    check("I2CSCAN 九个器件", scan == "OK 10,38,3C,44,49,50,57,6B,6F", scan)

    print("\n== SRAM 读写 ==")
    c0 = counters(s)
    pat = bytes((i * 7 + 3) & 0xFF for i in range(600))
    s.timeout = 5.0
    s.reset_input_buffer()
    s.write(b"SRAMW 4096 *600\n" + pat)
    r = s.readline().decode(errors="replace").strip()
    print("  SRAMW 4096 *600 →", r)
    s.reset_input_buffer()
    s.write(b"SRAMR 4096 600\n")
    got = read_exact(s, 600)
    print("  SRAMR 4096 600 → 一致" if got == pat else f"  SRAMR 不一致! 首错 {next((i for i in range(600) if got[i:i+1] != pat[i:i+1]), None)} len={len(got)}")
    check("SRAM 600 字节往返一致", got == pat, f"{len(got)} 字节")
    s.reset_input_buffer()
    s.write(b"SRAMR 4096 600\n")
    t0 = time.perf_counter()
    got = read_exact(s, 600)
    t1 = time.perf_counter()
    ok = s.readline().decode(errors="replace").strip()
    print(f"  重复读一致={got == pat} {600 / (t1 - t0) / 1000:.1f} KB/s  之后一行: {ok!r}")
    check("SRAM 重复读一致", got == pat and ok == "", f"之后一行 {ok!r}")
    # 读未写过的别的地址，确认地址真的生效
    s.reset_input_buffer()
    s.write(b"SRAMW 0 *16\n" + b"\x5A" * 16)          # 地址 0 不属于帧缓冲 0x400 和音符表 0x1000
    w0 = s.readline().decode(errors="replace").strip()
    s.reset_input_buffer()
    s.write(b"SRAMR 0 16\n")
    other = read_exact(s, 16)
    print("  地址 0 写 5A×16 再读回:", other.hex(), f"({w0})")
    check("SRAM 地址 0 写读一致，且与 4096 处内容不同", w0 == "OK" and other == b"\x5A" * 16 and other != pat[:16], other.hex())
    # 边界：最高地址
    s.reset_input_buffer()
    s.write(b"SRAMW 131055 *8\n" + b"\xA5" * 8)
    print("  SRAMW 131055 *8 →", s.readline().decode(errors="replace").strip())
    s.reset_input_buffer()
    s.write(b"SRAMR 131055 8\n")
    top = read_exact(s, 8)
    print("  SRAMR 131055 8 →", top.hex())
    check("SRAM 最高地址 131055 写读一致", top == b"\xA5" * 8, top.hex())
    print("  计数差:", counters(s), "(之前", c0, ")")

    print("\n== 超时机制 ==")
    s.reset_input_buffer()
    s.write(b"PIN")                     # 半行，不换行
    s.timeout = 4.0
    t0 = time.perf_counter()
    r = s.readline().decode(errors="replace").strip()
    dt = (time.perf_counter() - t0) * 1000
    print(f"  半行 2.3s 后: {r!r}（{dt:.0f}ms）")
    p = cmd(s, "PING")[0]
    print("  随后 PING:", p)
    check("半行超时 → ERR 7（约 2s），之后仍能通信", r.startswith("ERR 7") and 1800 <= dt <= 2800 and p.startswith("OK PONG"), f"{r!r} {dt:.0f}ms")

    s.reset_input_buffer()
    s.write(b"SRAMW 8192 *100\n" + b"\x01" * 10)   # 只给 10/100 字节
    s.timeout = 4.0
    t0 = time.perf_counter()
    r = s.readline().decode(errors="replace").strip()
    dt = (time.perf_counter() - t0) * 1000
    print(f"  载荷半途 0.5s 后: {r!r}（{dt:.0f}ms）")
    p = cmd(s, "PING")[0]
    print("  随后 PING:", p)
    check("载荷超时 → ERR 5（约 0.5s），之后仍能通信", r.startswith("ERR 5") and 400 <= dt <= 900 and p.startswith("OK PONG"), f"{r!r} {dt:.0f}ms")

    print("\n== 残行冲刷 ==")
    s.reset_input_buffer()
    s.write(b"\xff\xff\xfeJUNK")        # 乱码残行
    time.sleep(0.3)
    s.write(b"PING\n")
    s.timeout = 1.0
    lines = [s.readline().decode(errors="replace").strip() for _ in range(2)]
    print("  直接 PING（接在残行后）:", lines)
    print("  RXCOUNT:", cmd(s, "RXCOUNT")[0])
    check("残行接上 PING → ERR 1 unknown（握手靠先发换行冲掉残行）", lines[0].startswith("ERR 1"), lines[0])
    print("RST   :", cmd(s, "RSTINFO")[0])
    s.close()
    print("\n结果：", "全部通过" if not fails else f"有 {fails} 项失败")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
