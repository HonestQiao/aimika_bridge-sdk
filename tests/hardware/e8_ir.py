#!/usr/bin/env python3
"""E8：红外边沿捕获（固件 v0.2.x）。

没有遥控器时能做的：
  1. 核对 IOC 配置（RB0 双沿中断、上拉、空闲电平）
  2. 回环：用 WR 把 RB0 的中断标志置 1，中断服务程序会照常记一条"边沿"——
     验证"中断 → 读 TMR1 → 入环形缓冲 → IRREAD 输出"整条路径
  3. 电脑端 NEC 解码器自测（合成波形）
有遥控器时：
  python3 e8_ir.py --live      然后对着板子按键（约 10 秒）
"""
import argparse
import statistics
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, find_port, handshake  # noqa: E402
import irdecode  # noqa: E402

IOCBF = "0F0D"


def parse_irread(r):
    """'OK 1234/1,5678/0 drop=0' → [(t, level), ...]"""
    if not r.startswith("OK"):
        return None
    body = r[3:].split(" drop=")[0].strip()
    if body == "none":
        return []
    out = []
    for item in body.split(","):
        t, lv = item.split("/")
        out.append((int(t, 16), int(lv)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--release", action="store_true",
                    help="发布版（AIMIKA_BRIDGE_DIAG=0）：跳过依赖 RD/WR 诊断命令的 IOC 核对与回环，只做 NEC 自测 + 实收解码")
    a = ap.parse_args()

    print("== NEC 解码器自测 ==")
    ok = irdecode.selftest()
    b, s = handshake(a.port or find_port())
    if not s:
        print("板子不回话"); return 3
    if a.release:
        print("\n== 发布版：跳过 IOC 核对与软件置标志回环（依赖 RD/WR 诊断命令，发布版已关闭）==")
    else:
        print("\n== IOC 配置 ==")
        regs = {n: cmd(s, f"RD {addr}")[0].split()[-1] for n, addr in
                (("IOCBP", "0F0F"), ("IOCBN", "0F0E"), ("IOCBF", "0F0D"), ("PIE0", "0EBD"), ("WPUB", "0F13"))}
        pins = cmd(s, "PINS")[0]
        print("  ", regs, pins)
        exp = regs["IOCBP"] == "01" and regs["IOCBN"] == "01" and (int(regs["PIE0"], 16) & 0x10) and (int(regs["WPUB"], 16) & 1)
        print("  RB0 双沿中断已开、全局 IOCIE 已开、上拉已开：", "是" if exp else "否 <--")
        print("  RB0 空闲电平（红外接收头空闲为高）：", "高" if int(pins.split("B=")[1].split()[0], 16) & 1 else "低 <--")

        print("\n== 回环：软件置 RB0 中断标志（两条命令背靠背发，间隔远小于 16 位计时器的 32.8ms 回绕）==")
        cmd(s, "IRSTART")
        for gap_ms in (0, 5, 10):
            cmd(s, "IRSTART")
            s.reset_input_buffer()
            s.write(b"WR 0F0D 01\n")
            if gap_ms:
                time.sleep(gap_ms / 1000.0)
            s.write(b"WR 0F0D 01\n")
            time.sleep(0.03)
            e = parse_irread(cmd(s, "IRREAD")[0])
            if e is None or len(e) != 2:
                print("  没记到两条边沿:", e); ok = False; continue
            d = (e[1][0] - e[0][0]) & 0xFFFF
            lv = {x[1] for x in e}
            print(f"  两条边沿相隔 {d * 0.5 / 1000:.2f}ms（两条命令本身相隔约 3ms{' + ' + str(gap_ms) + 'ms' if gap_ms else ''}），记录电平 {lv}")
            if not (0.4 <= d * 0.5 / 1000.0 <= 4.0 + gap_ms + 2.0) or lv != {1}:
                ok = False
                print("    <-- 时间或电平不对")
        print("  IRREAD 原样:", cmd(s, "IRREAD")[0][:80])

    if a.live:
        print(f"\n== 实收：请在 {a.seconds:.0f} 秒内对着板子按遥控器 ==")
        cmd(s, "IRSTART")
        t_end = time.time() + a.seconds
        edges = []
        while time.time() < t_end:
            e = parse_irread(cmd(s, "IRREAD", timeout=0.5)[0])
            if e:
                edges += e
                if len(edges) > 4000:
                    edges = edges[-4000:]
            time.sleep(0.01)
        print(f"  共收到 {len(edges)} 个边沿")
        frames = irdecode.decode_edges(edges)
        for addr, c, rep in frames[:30]:
            print(f"  地址 0x{addr:04X} 命令 0x{c:02X}" if not rep else "  重复码")
        if not edges:
            print("  一个边沿都没收到：遥控器没对准、没装电池，或接收头有问题")
    print("\nRST:", cmd(s, "RSTINFO")[0])
    s.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
