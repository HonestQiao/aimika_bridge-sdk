#!/usr/bin/env python3
"""E5：声音 / LED / 马达 / 串口溢出恢复（固件 v0.2.3 起）。

  LED   ：各占空比下多次读 RA4 引脚，高电平比例应 ≈ duty/1024（低电平点亮，1023≈灭）
  TONE  ：SP1(RC2 蜂鸣器) / SP2(RA3 → U3 功放) 各频率发连续音，TONEM 实测，算相对误差
          覆盖两段时基：<490Hz 用 MFINTOSC 31.25kHz，≥490Hz 用 FOSC/4
  MOTOR ：RB5 电平随时间（到点自停），超限封顶
  OVR   ：IRQOFF 期间灌字节 → 真正的接收溢出 → 之后 PING 必须恢复

注意：会出声、马达会震。  用法：python3 e5_sound.py [--port ...] [--no-sound] [--no-motor]
"""
import argparse
import statistics
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, counters, find_port, handshake  # noqa: E402

RA4, RB5 = 0x10, 0x20


def pin_ratio(s, port, mask, n=300):
    hi = 0
    for _ in range(n):
        r = cmd(s, "PINS")[0]
        v = int(r.split(f"{port}=")[1].split()[0], 16)
        hi += 1 if v & mask else 0
    return hi / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--no-sound", action="store_true")
    ap.add_argument("--no-motor", action="store_true")
    a = ap.parse_args()

    b, s = handshake(a.port or find_port())
    if not s:
        print("板子不回话")
        return 3
    print("HELLO:", cmd(s, "HELLO")[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    rc = 0

    print("\n== LED（RA4 高电平比例）==")
    cmd(s, "BLINK 0")
    for duty in (0, 1, 128, 256, 512, 768, 1022, 1023):
        cmd(s, f"LED {duty}")
        time.sleep(0.03)
        hi = pin_ratio(s, "A", RA4)
        exp = (duty + 1) / 1024
        flag = "" if abs(hi - exp) < 0.06 else "  <-- 偏离"
        print(f"  LED {duty:4d}: 实测 {hi * 100:5.1f}%  期望 {exp * 100:5.1f}%{flag}")
        if flag:
            rc = 1

    if not a.no_motor:
        print("\n== 马达（RB5）==")
        print("  MOTOR 1000 →", cmd(s, "MOTOR 1000")[0], " 立刻读 RB5 比例", f"{pin_ratio(s, 'B', RB5, 40):.2f}")
        time.sleep(1.3)
        print("  1.3s 后 RB5 比例", f"{pin_ratio(s, 'B', RB5, 40):.2f}", "(应为 0)")
        print("  MOTOR 9000 →", cmd(s, "MOTOR 9000")[0], "(固件封顶 2000ms)")
        time.sleep(2.4)
        print("  2.4s 后 RB5 比例", f"{pin_ratio(s, 'B', RB5, 40):.2f}", "(应为 0)")
        print("  MOTOR 1000 →", cmd(s, "MOTOR 1000")[0], " 再 MOTOR 0 →", cmd(s, "MOTOR 0")[0],
              " RB5 比例", f"{pin_ratio(s, 'B', RB5, 40):.2f}", "(应为 0)")

    if not a.no_sound:
        print("\n== 声音（TONEM 实测频率；CAPD 查方波对称性）==")
        plan = ((1, "SP1 蜂鸣器", (30, 55, 110, 220, 262, 330, 440, 485, 490, 523, 976, 1000, 1953, 2000, 3906, 4000, 7812, 8000, 10000)),
                (2, "SP2 扬声器", (490, 523, 976, 1000, 1953, 2000, 3906, 4000, 7812, 8000, 10000)))
        for dev, name, freqs in plan:
            print(f"  [{name}]")
            for hz in freqs:
                cmd(s, f"TONE {dev} {hz} 0")
                r, ms = cmd(s, f"TONEM {dev}", timeout=6.0)
                if dev == 2:
                    cmd(s, "WR 0EF4 07")            # SP2 的波形要借 RC2 看：临时把 PWM3 镜像过去
                c = cmd(s, "CAPD 12 83 8", timeout=6.0)[0]
                if dev == 2:
                    cmd(s, "WR 0EF4 05")            # 恢复 CCP1 → RC2
                cmd(s, "TONE 0")
                if not r.startswith("OK "):
                    print(f"    {hz:5d}Hz: TONEM {r!r}  CAPD {c}"); rc = 1; continue
                m = int(r.split()[1])
                f = dict(kv.split("=") for kv in c.split()[1:] if "=" in kv)
                sym = ""
                if "min" not in f:
                    sym = f"  CAPD {c} <--"; rc = 1
                else:
                    mn, mx = int(f["min"]), int(f["max"])
                    if dev == 2:
                        # 扬声器 10% 占空比：短间隔/长间隔 ≈ 1:9
                        ratio = mn / (mn + mx)
                        sym = f"  占空比 {ratio * 100:4.1f}%（名义≤10%）" + ("" if 0.05 <= ratio <= 0.12 else "  <-- 异常")
                    else:
                        sym = f"  半周期 {mn * 0.5:.1f}/{mx * 0.5:.1f}µs" + ("" if mn == mx else f"  <-- 不对称")
                        if mn != mx: rc = 1
                if m == 0:
                    print(f"    {hz:5d}Hz: 没测到 {c}"); rc = 1; continue
                err = (m - hz) / hz * 1e6
                bad = abs(err) >= 15000
                print(f"    {hz:5d}Hz: 实测 {m:5d}  {err:+6.0f} ppm ({ms:4.0f}ms){sym}{'  <-- 频偏' if bad else ''}")
                if bad: rc = 1
                time.sleep(0.03)
        print("  TONE 2 440 100 →", cmd(s, "TONE 2 440 100")[0], "(扬声器最低 490Hz)")
        # 带时长自停
        print("  TONE 1 2000 300 →", cmd(s, "TONE 1 2000 300")[0], " 立刻 TONEM:", cmd(s, "TONEM 1", timeout=6.0)[0])
        time.sleep(0.4)
        print("  0.4s 后 TONEM:", cmd(s, "TONEM 1", timeout=6.0)[0], "(应为 0，已自停)")
        print("  TONE 1 100 300 →", cmd(s, "TONE 1 100 300")[0], " TONEM:", cmd(s, "TONEM 1", timeout=6.0)[0])
        time.sleep(0.4)
        print("  0.4s 后 TONEM:", cmd(s, "TONEM 1", timeout=6.0)[0], "(应为 0，低音也能自停)")
        print("  两路同响: ", cmd(s, "TONE 1 1000 0")[0], cmd(s, "TONE 2 2000 0")[0], " TONEM 2 →", cmd(s, "TONEM 2", timeout=6.0)[0])
        cmd(s, "TONE 0")

    print("\n== 接收溢出恢复 ==")
    c0 = counters(s)
    s.reset_input_buffer()
    s.write(b"IRQOFF 120\n")
    s.readline()
    s.write(b"\xa5" * 900)
    s.flush()
    time.sleep(0.5)
    # 灌入的字节没有换行，残留在固件行缓冲里；补一个换行把它冲掉，再读计数
    s.reset_input_buffer()
    s.write(b"\n")
    s.timeout = 1.0
    s.readline()                                 # 固件对这行回 ERR 1 unknown
    c1 = counters(s)
    print(f"  灌 900 字节期间关中断 120ms：total +{c1['total'] - c0['total']} ovr +{c1['ovr'] - c0['ovr']} "
          f"ferr +{c1['ferr'] - c0['ferr']} ldrop +{c1['ldrop'] - c0['ldrop']}")
    ok = 0
    for _ in range(20):
        if cmd(s, "PING", timeout=1.0)[0].startswith("OK PONG"):
            ok += 1
    print(f"  之后 PING {ok}/20", "恢复" if ok == 20 else "!! 没恢复")
    if ok != 20:
        rc = 1

    # 错波特率 → 帧错误，再恢复
    print("  换成错波特率 57600 发乱码（制造帧错误）…")
    s.close()
    import serial
    s2 = serial.Serial(a.port or find_port(), 57600, timeout=0.5, write_timeout=5)
    s2.write(b"PING PING PING 0123456789\n")
    time.sleep(0.3)
    s2.close()
    b, s = handshake(a.port or find_port())
    c2 = counters(s)
    print(f"  回到 115200：ferr 累计 {c2['ferr']} ovr {c2['ovr']}；PING:", cmd(s, "PING")[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    s.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
