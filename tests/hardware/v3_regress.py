#!/usr/bin/env python3
"""固件 v1.0（协议 1）上板回归：只测 v0.3 新加的东西，基础收发/OLED/SRAM 由原有脚本回归。

  HELLO 带 dev 表；KEYS 锁存格式；IR 32 位时间戳（软件置标志回环）+ IRSTART 清丢弃数；
  MELODY 逐音符播放（用 TONEM 实测正在响的频率）、TONE <dev> 0 只停一路；
  诊断命令在 AIMIKA_BRIDGE_DIAG=1 的构建里存在；看门狗（WDTTEST → 约 2 秒后被复位，RSTINFO 里有 WDT）。

用法：python3 v3_regress.py [--port /dev/cu.xxx] [--no-wdt]
"""
import argparse
import struct
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, handshake  # noqa: E402

ok_all = True


def check(name, cond, detail=""):
    global ok_all
    ok_all &= bool(cond)
    print(f"  [{'OK' if cond else '失败'}] {name}  {detail}")
    return bool(cond)


def parse_ir(r):
    if not r.startswith("OK"):
        return None, None
    body, _, tail = r[3:].partition(" drop=")
    edges = [(int(t, 16), int(lv)) for t, lv in (item.split("/") for item in body.split(",") if item and item != "none")]
    return edges, int(tail)


def hz_of(s, dev, timeout=6.0):
    """TONEM 的实测频率。没有声音时固件要等满保护计数才回 0，所以超时给长一点。"""
    r = cmd(s, f"TONEM {dev}", timeout=timeout)[0].split()
    return int(r[1]) if len(r) > 1 and r[1].isdigit() else -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--no-wdt", action="store_true", help="跳过看门狗测试（它会让板子复位）")
    ap.add_argument("--release", action="store_true", help="发布版（AIMIKA_BRIDGE_DIAG=0）：诊断命令应全部 ERR 1，并跳过 WDTTEST")
    a = ap.parse_args()

    baud, s = handshake(a.port)
    if not s:
        print("板子不回话")
        return 3
    hello = cmd(s, "HELLO")[0]
    print("HELLO:", hello)
    boots0 = int(cmd(s, "RSTINFO")[0].split("boots=")[1].split()[0])

    print("\n== HELLO ==")
    check("固件 1.0.x、协议 1", "fw=1.0." in hello and "proto=1" in hello)
    dev = hello.split("dev=")[1].split() if "dev=" in hello else []
    check("带器件表", bool(dev), dev[0] if dev else "")
    scan = cmd(s, "I2CSCAN", timeout=2.0)[0][3:]
    check("器件表与现扫一致", bool(dev) and dev[0] == scan, f"现扫 {scan}")

    print("\n== KEYS 锁存格式 ==")
    r = cmd(s, "KEYS")[0]
    check("格式 cur/press/rel", r.startswith("OK cur=") and "press=" in r and "rel=" in r, r)
    check("没人按时全 0", r == "OK cur=00 press=00 rel=00")
    pins = cmd(s, "PINS")[0]
    check("PINS 可读", pins.startswith("OK A="), pins)

    print("\n== 红外：32 位时间戳 + 软件置标志回环 ==")
    # 本段靠诊断命令 WR 0F0D 01 往 IOCBF 写标志来模拟边沿；发布版关闭了 WR，故整段跳过。
    if a.release:
        cmd(s, "IRSTART")
        edges, drop = parse_ir(cmd(s, "IRREAD")[0])
        check("IRSTART 后丢弃数为 0", drop == 0, f"drop={drop}")
        print("  [跳过] 软件置标志回环依赖 WR 诊断命令（发布版已关闭）")
    else:
        cmd(s, "IRSTART")
        edges, drop = parse_ir(cmd(s, "IRREAD")[0])
        check("IRSTART 后丢弃数为 0", drop == 0, f"drop={drop}")
        for gap_ms in (0, 5, 10, 20):
            cmd(s, "IRSTART")
            s.reset_input_buffer()
            s.write(b"WR 0F0D 01\n")
            if gap_ms:
                time.sleep(gap_ms / 1000.0)
            s.write(b"WR 0F0D 01\n")
            time.sleep(0.03)
            edges, drop = parse_ir(cmd(s, "IRREAD")[0])
            if not check(f"间隔 {gap_ms}ms：记到两条", edges is not None and len(edges) == 2, str(edges)):
                continue
            (t1, l1), (t2, l2) = edges
            dt_ms = (t2 - t1) * 0.5 / 1000.0
            check("  时间戳是 32 位、递增、电平为 1", t1 > 0xFFFF and t2 > t1 and l1 == 1 and l2 == 1,
                  f"t1={t1:08X} t2={t2:08X}")
            lo = 0.4 if gap_ms == 0 else gap_ms
            check(f"  两条相隔 {dt_ms:.2f}ms，应在 {lo:.1f}–{gap_ms + 8:.0f}ms", lo <= dt_ms <= gap_ms + 8)
        cmd(s, "IRSTART")                                 # 环形缓冲 32 项留一项区分空/满，实际容量 31：连置 40 次，应读到 31、丢 9
        s.reset_input_buffer()
        for _ in range(40):
            s.write(b"WR 0F0D 01\n")
            s.readline()
        edges, drop = parse_ir(cmd(s, "IRREAD")[0])
        check("40 个边沿：读到 31、丢 9", edges is not None and len(edges) == 31 and drop == 9,
              f"读到 {len(edges or [])} drop={drop}")
    cmd(s, "IRSTART")
    edges, drop = parse_ir(cmd(s, "IRREAD")[0])
    check("IRSTART 再清零", edges == [] and drop == 0, f"{edges} drop={drop}")

    print("\n== MELODY：逐音符播放（蜂鸣器） ==")
    notes = [(1000, 1200), (0, 400), (500, 1500), (2000, 600)]     # 时间轴：0–1.2s 1000Hz，1.6–3.1s 500Hz，3.1–3.7s 2000Hz
    data = b"".join(struct.pack("<HH", hz, ms) for hz, ms in notes)
    s.reset_input_buffer()
    s.write(b"MELODY 1 *16\n" + data)
    r = s.readline().decode(errors="replace").strip()
    check("音符表下发 → OK", r == "OK", r)
    st = cmd(s, "MELODY")[0]
    check("开始播放", "done=0" in st and "total=4" in st, st)
    check("第一个音符实测 1000Hz", hz_of(s, 1) == 1000)
    time.sleep(1.65)
    check("1.65s 处第三个音符实测 500Hz", hz_of(s, 1) == 500)
    time.sleep(1.42)
    check("3.15s 处第四个音符实测 2000Hz", hz_of(s, 1) == 2000)
    st = cmd(s, "MELODY")[0]
    check("最后一个音符已排（done=1 pos=4）", "done=1" in st and "pos=4" in st, st)
    time.sleep(0.6)
    t0 = time.time()                                      # v0.3.1 起静默时最多等 700ms（v0.3.0 是好几秒，会把看门狗触发）
    hz = hz_of(s, 1)
    check("最后一个音符到点自停（实测 0Hz）", hz == 0, f"{hz}")
    check("静默时 TONEM 1.2 秒内返回", time.time() - t0 < 1.2, f"{time.time() - t0:.2f}s")
    check("MELODY 3 *4 → ERR 2", cmd(s, "MELODY 3 *4")[0].startswith("ERR 2"))
    check("MELODY 1 *5 → ERR 2", cmd(s, "MELODY 1 *5")[0].startswith("ERR 2"))
    check("MELODY 1 *1028 → ERR 2", cmd(s, "MELODY 1 *1028")[0].startswith("ERR 2"))

    print("\n== TONE <dev> 0 只停一路；手动发声打断旋律 ==")
    cmd(s, "TONE 1 1000 0")
    cmd(s, "TONE 2 800 0")
    cmd(s, "TONE 1 0")
    hz = hz_of(s, 2)                                      # PWM 分频后 800Hz 实际约 801Hz
    check("停了蜂鸣器，扬声器还在 800Hz", 797 <= hz <= 806, f"{hz}")
    check("蜂鸣器已停（实测 0Hz）", hz_of(s, 1) == 0)
    s.reset_input_buffer()
    s.write(b"MELODY 2 *8\n" + struct.pack("<HH", 1000, 3000) + struct.pack("<HH", 1200, 3000))
    check("扬声器旋律 → OK", s.readline().strip() == b"OK")
    check("扬声器在响 1000Hz", hz_of(s, 2) == 1000)
    cmd(s, "TONE 2 900 200")                              # 手动发声
    st = cmd(s, "MELODY")[0]
    check("手动发声后旋律结束（done=1）", "done=1" in st, st)
    cmd(s, "TONE 0")

    print("\n== 诊断命令（%s） ==" % ("发布版应全部 ERR 1" if a.release else "AIMIKA_BRIDGE_DIAG=1 的构建应存在"))
    for c in ("OLEDSTAT", "IRQOFF x", "RD 0F0D", "TICK x", "CAPD x", "WR 0F0D 00", "OLEDDIAG 1 1"):   # 0F0D = IOCBF，写 0 只是清标志
        r = cmd(s, c)[0]
        if a.release:
            check(f"{c.split()[0]} 已关闭", r.startswith("ERR 1"), r[:44])
        else:
            check(f"{c.split()[0]} 存在", not r.startswith("ERR 1"), r[:44])
    if not a.release:
        cmd(s, "OLEDDIAG 0 1")                            # 恢复默认：查应答、刷屏时开中断

    print("\n== 串口收发计数 ==")
    r = cmd(s, "RXCOUNT")[0]
    print("  ", r)
    check("没有溢出/帧错/丢弃", all(f"{k}=0" in r for k in ("ovr", "ferr", "tdrop", "pdrop", "ldrop")), "")
    boots1 = int(cmd(s, "RSTINFO")[0].split("boots=")[1].split()[0])
    check("到这里板子没有意外复位（看门狗测试之前）", boots1 == boots0, f"boots {boots0} → {boots1}")

    if a.no_wdt or a.release:
        print("\n跳过看门狗测试" + ("（发布版无 WDTTEST 诊断命令）" if a.release else ""))
    else:
        print("\n== 看门狗 ==")
        before = cmd(s, "RSTINFO")[0]
        boots = int(before.split("boots=")[1].split()[0])
        cmd(s, "TONE 1 1000 0")                          # 故意让蜂鸣器响着：复位后必须是安静的
        r = cmd(s, "WDTTEST")[0]
        t0 = time.time()
        s.close()
        after, elapsed = None, 0.0
        while time.time() - t0 < 12:
            time.sleep(0.3)
            try:
                _, s2 = handshake(a.port)
            except Exception:  # noqa: BLE001
                continue
            if s2:
                elapsed = time.time() - t0
                after = cmd(s2, "RSTINFO")[0]
                quiet = hz_of(s2, 1) == 0
                s2.close()
                break
        check("WDTTEST → OK", r == "OK", r)
        check("约 2–7 秒后重新应答", after is not None and 1.0 <= elapsed <= 7.5,
              f"{elapsed:.1f}s" if after else "12 秒内没有恢复")
        if after:
            check("复位原因含 WDT", "WDT" in after.split("prev=")[0], after)
            check("启动次数 +1", int(after.split("boots=")[1].split()[0]) == boots + 1, f"{boots} → {after.split()[1]}")
            check("不是 RESET 命令造成的（req:0）", "req:0" in after, after.split("prev=")[1])
            check("复位后蜂鸣器是停的（上电静默）", quiet)

    print("\n结果：", "全部通过" if ok_all else "有失败项")
    if getattr(s, "is_open", False):
        s.close()
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
