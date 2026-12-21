import random
import unittest

import helpers  # noqa: F401
from aimika_bridge.irdecode import EdgeUnwrapper, decode_edges
from aimika_bridge.sim import nec_pulses


def edges(pulses, t0=1000):
    """[(电平, 微秒)] → [(时刻, 该时刻之后的电平)]，最后补一个收尾边沿（下一帧的引导码把线拉低）。"""
    out = []
    t = t0
    for level, us in pulses:
        out.append((t, level))
        t += us
    out.append((t, 0))
    return out


class TestDecode(unittest.TestCase):
    def test_standard_frame(self):
        self.assertEqual(decode_edges(edges(nec_pulses(0x00, 0x45))), [(0x00, 0x45, False)])
        self.assertEqual(decode_edges(edges(nec_pulses(0xE0, 0xFE))), [(0xE0, 0xFE, False)])

    def test_extended_frame(self):
        self.assertEqual(decode_edges(edges(nec_pulses(0x1234, 0x12))), [(0x1234, 0x12, False)])

    def test_frame_then_repeats(self):
        e = edges(nec_pulses(0x04, 0x00))
        t = e[-1][0] + 40000
        for _ in range(2):
            e += edges(nec_pulses(0, 0, True), t0=t)
            t += 110000
        self.assertEqual(decode_edges(e), [(0x04, 0x00, False), (None, None, True), (None, None, True)])

    def test_jitter(self):
        rnd = random.Random(7)
        clean = edges(nec_pulses(0x12, 0x34))
        noisy = [clean[0]]
        for i in range(1, len(clean)):
            gap = clean[i][0] - clean[i - 1][0]
            noisy.append((noisy[-1][0] + max(50, int(gap * rnd.uniform(0.8, 1.2))), clean[i][1]))
        self.assertEqual(decode_edges(noisy), [(0x12, 0x34, False)])

    def test_garbage(self):
        self.assertEqual(decode_edges([]), [])
        self.assertEqual(decode_edges([(0, 1), (5, 0), (9, 1), (12, 0)]), [])
        # 命令反码不对的不是 NEC 帧
        bad = edges([(0, 9000), (1, 4500)] + [(0, 560), (1, 560)] * 32)
        self.assertEqual(decode_edges(bad), [])


class TestUnwrapper(unittest.TestCase):
    def test_16bit_wrap(self):
        u = EdgeUnwrapper()
        a = u.feed([(65500, 0), (100, 1)], 16)          # 跨过 65536 回绕：实际相隔 136 拍
        self.assertEqual(a, [(65500, 0), (65636, 1)])
        b = u.feed([(400, 0), (900, 1)], 16)
        self.assertEqual(b, [(65936, 0), (66436, 1)])

    def test_32bit_untouched(self):
        u = EdgeUnwrapper()
        self.assertEqual(u.feed([(10, 0), (500000, 1)], 32), [(10, 0), (500000, 1)])


if __name__ == "__main__":
    unittest.main()
