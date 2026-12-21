"""NEC 红外协议解码（纯 Python）。输入是边沿序列 [(微秒, 该边沿之后的电平)]，输出 (地址, 命令, 是否重复码)。

红外接收头输出是反相的：空闲为高，载波期间为低。
NEC 一帧：9ms 低 + 4.5ms 高 引导码，然后 32 位，低位在前；
  位 0 = 560µs 低 + 560µs 高      位 1 = 560µs 低 + 1.68ms 高
按住不放时每 110ms 发一个重复码：9ms 低 + 2.25ms 高。
时间容差按接收头（R55 4.7k + C61 10nF，τ≈47µs）造成的边沿延迟放宽到 ±30%。
"""

from __future__ import annotations

LEAD_L = (7000, 12000)
LEAD_H = (3300, 6000)
REP_H = (1700, 2900)
BIT_L = (350, 900)
ZERO_H = (350, 1000)
ONE_H = (1000, 2400)


def decode_edges(edges) -> list[tuple[int | None, int | None, bool]]:
    """edges: [(t_us, level_after)] 按时间先后。返回 [(addr, cmd, is_repeat), ...]；解不出返回 []"""
    if len(edges) < 3:
        return []
    pulses = []                                   # 边沿序列 → [(电平, 时长)]
    for i in range(len(edges) - 1):
        d = edges[i + 1][0] - edges[i][0]
        if d <= 0 or d > 200000:                  # 噪声或时序断裂
            continue
        pulses.append((edges[i][1], d))
    out = []
    i = 0
    n = len(pulses)
    while i < n - 1:
        lv0, d0 = pulses[i]
        lv1, d1 = pulses[i + 1]
        if lv0 == 0 and LEAD_L[0] <= d0 <= LEAD_L[1] and lv1 == 1:
            if REP_H[0] <= d1 <= REP_H[1]:
                out.append((None, None, True))
                i += 2
                continue
            if LEAD_H[0] <= d1 <= LEAD_H[1]:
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
                    if cmdn != (cmd ^ 0xFF):      # 命令反码不对：不是 NEC 帧
                        continue
                    # 高字节是低字节的反码 → 标准 NEC（8 位地址）；否则是扩展 NEC（16 位地址）
                    addr = lo if hi == (lo ^ 0xFF) else (v & 0xFFFF)
                    out.append((addr, cmd, False))
                continue
        i += 1
    return out


class EdgeUnwrapper:
    """把固件给的 16 位时间戳（每 32.768ms 回绕）接成连续的时间。
    同一帧 NEC 里相邻边沿最多隔 9ms，所以按 65536 取模求差就行。32 位时间戳不需要它。"""

    def __init__(self, raw: int = 0, total: int = 0, started: bool = False):
        self.raw = raw
        self.total = total
        self.started = started

    def feed(self, entries, bits: int) -> list[tuple[int, int]]:
        """entries: [(原始时间戳, 电平)]，返回 [(连续时间戳, 电平)]。"""
        mod = 1 << bits
        out = []
        for t, lv in entries:
            if bits >= 32 or not self.started:
                self.total = t
                self.started = True
            else:
                self.total += (t - self.raw) & (mod - 1)
            self.raw = t
            out.append((self.total, lv))
        return out
