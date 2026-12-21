#!/usr/bin/env python3
"""NEC 红外协议解码（纯 Python，无依赖）。输入是"边沿时间戳（微秒）+ 该边沿之后的电平"序列，
输出 (地址, 命令, 是否重复码)。后面直接搬进 SDK。

红外接收头输出是反相的：空闲为高，载波期间为低。
NEC 一帧：9ms 低 + 4.5ms 高 引导码，然后 32 位，低位在前；
  位 0 = 560µs 低 + 560µs 高      位 1 = 560µs 低 + 1.68ms 高
按住不放时每 110ms 发一个重复码：9ms 低 + 2.25ms 高。
时间容差按接收头（R55 4.7k + C61 10nF，τ≈47µs）造成的边沿延迟放宽到 ±30%。
"""

LEAD_L = (7000, 12000)
LEAD_H = (3300, 6000)
REP_H = (1700, 2900)
BIT_L = (350, 900)
ZERO_H = (350, 1000)
ONE_H = (1000, 2400)


def decode_edges(edges):
    """edges: [(t_us, level_after)] 按时间先后。返回 [(addr, cmd, is_repeat), ...]；解不出返回 []"""
    if len(edges) < 3:
        return []
    out = []
    # 把边沿序列变成"脉冲"序列：[(电平, 时长)]
    pulses = []
    for i in range(len(edges) - 1):
        d = edges[i + 1][0] - edges[i][0]
        if d <= 0 or d > 200000:            # 噪声或时序断裂
            continue
        pulses.append((edges[i][1], d))
    i = 0
    n = len(pulses)
    while i < n - 1:
        lv0, d0 = pulses[i]
        lv1, d1 = pulses[i + 1]
        if lv0 == 0 and LEAD_L[0] <= d0 <= LEAD_L[1]:
            if lv1 == 1 and REP_H[0] <= d1 <= REP_H[1]:
                out.append((None, None, True))
                i += 2
                continue
            if lv1 == 1 and LEAD_H[0] <= d1 <= LEAD_H[1]:
                i += 2
                bits = []
                ok = True
                for _ in range(32):
                    if i + 1 >= n:
                        ok = False
                        break
                    bl, dl = pulses[i]
                    bh, dh = pulses[i + 1]
                    if bl != 0 or bh != 1 or not (BIT_L[0] <= dl <= BIT_L[1]):
                        ok = False
                        break
                    if ZERO_H[0] <= dh <= ZERO_H[1]:
                        bits.append(0)
                    elif ONE_H[0] <= dh <= ONE_H[1]:
                        bits.append(1)
                    else:
                        ok = False
                        break
                    i += 2
                if ok and len(bits) == 32:
                    v = 0
                    for b in reversed(bits):
                        v = (v << 1) | b
                    lo = v & 0xFF
                    hi = (v >> 8) & 0xFF
                    cmd = (v >> 16) & 0xFF
                    cmdn = (v >> 24) & 0xFF
                    if cmdn != (cmd ^ 0xFF):            # 命令反码不对：不是 NEC 帧
                        continue
                    # 高字节是低字节的反码 → 标准 NEC（8 位地址）；否则是扩展 NEC（16 位地址）
                    addr = lo if hi == (lo ^ 0xFF) else (v & 0xFFFF)
                    out.append((addr, cmd, False))
                continue
        i += 1
    return out


def _synth(addr, cmd, t0=1000, repeat=False):
    """造一帧 NEC 的边沿序列，供测试"""
    e = []
    t = t0

    def pulse(level, us):
        nonlocal t
        e.append((t, level))
        t += us

    pulse(0, 9000)
    pulse(1, 2250 if repeat else 4500)
    if repeat:
        e.append((t, 0))                   # 下一个引导码把电平拉低，收尾用
        return e
    v = (addr & 0xFFFF) | ((addr & 0xFF) ^ 0xFF) << 16 if addr <= 0xFF else addr | (cmd ^ 0xFF) << 24 | cmd << 16
    if addr <= 0xFF:
        v = (addr | ((addr ^ 0xFF) << 8) | (cmd << 16) | ((cmd ^ 0xFF) << 24))
    for i in range(32):
        pulse(0, 560)
        pulse(1, 1690 if (v >> i) & 1 else 560)
    e.append((t, 0))
    return e


def selftest():
    ok = True
    for addr, cmd in ((0x00, 0x45), (0x04, 0x00), (0xE0, 0xFE), (0x1234, 0x12)):   # 0x1234：扩展 NEC 16 位地址
        e = _synth(addr, cmd)
        r = decode_edges(e)
        good = len(r) == 1 and r[0][0] == addr and r[0][1] == cmd and not r[0][2]
        print(f"  地址 0x{addr:04X} 命令 0x{cmd:02X} → {r}  {'OK' if good else '失败'}")
        ok &= good
    e = _synth(0x00, 0x45) + _synth(0, 0, repeat=True) + _synth(0, 0, repeat=True)
    r = decode_edges(e)
    good = len(r) == 3 and r[1][2] and r[2][2]
    print(f"  一帧 + 两个重复码 → {r}  {'OK' if good else '失败'}")
    # 边沿抖动 ±20% 仍能解
    import random
    random.seed(7)
    e2 = [(t, l) for t, l in _synth(0x12, 0x34)]
    noisy = [e2[0]]
    for i in range(1, len(e2)):
        noisy.append((noisy[-1][0] + max(50, int((e2[i][0] - e2[i - 1][0]) * random.uniform(0.8, 1.2))), e2[i][1]))
    r = decode_edges(noisy)
    good = len(r) == 1 and r[0][0] == 0x12 and r[0][1] == 0x34
    print(f"  每个边沿随机抖动 ±20% → {r}  {'OK' if good else '失败'}")
    ok &= good
    r = decode_edges([(0, 1), (5, 0), (9, 1), (12, 0)])
    good = r == []
    print(f"  乱码 → {r}  {'OK' if good else '失败'}")
    ok &= good
    return ok


if __name__ == "__main__":
    import sys
    print("NEC 解码器自测：")
    sys.exit(0 if selftest() else 1)
