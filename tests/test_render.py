import os
import random
import tempfile
import unittest

import helpers  # noqa: F401
from PIL import Image

from aimika_bridge import fonts
from aimika_bridge.render import Screen, frame_to_image, pack, unpack


class TestPack(unittest.TestCase):
    def test_mapping(self):
        px = bytearray(8192)
        px[0 * 128 + 5] = 255          # (x=5, y=0)   → 第 0 页第 5 列的 bit0
        px[9 * 128 + 5] = 255          # (x=5, y=9)   → 第 1 页第 5 列的 bit1
        px[63 * 128 + 127] = 255       # (x=127, y=63) → 第 7 页第 127 列的 bit7
        f = pack(bytes(px))
        self.assertEqual(len(f), 1024)
        self.assertEqual((f[5], f[128 + 5], f[7 * 128 + 127]), (1, 2, 128))
        self.assertEqual(sum(f), 131)

    def test_roundtrip(self):
        rnd = random.Random(7)
        for _ in range(5):
            f = bytes(rnd.randrange(256) for _ in range(1024))
            self.assertEqual(pack(unpack(f)), f)

    def test_sizes(self):
        with self.assertRaises(ValueError):
            pack(bytes(10))
        with self.assertRaises(ValueError):
            unpack(bytes(10))


class TestScreen(unittest.TestCase):
    def test_blank(self):
        self.assertEqual(Screen().to_bytes(), bytes(1024))

    def test_text_ascii(self):
        n = sum(b != 0 for b in Screen().text("Hi", size=16).to_bytes())
        self.assertGreater(n, 10)

    def test_text_cjk(self):
        if fonts._cjk_font_path() is None:
            self.skipTest("这台机器上没找到中文字体")
        n = sum(b != 0 for b in Screen().text("你好，米卡", size=16).to_bytes())
        self.assertGreater(n, 40)

    def test_multiline_and_clear(self):
        s = Screen().text("a\nb", size=12)
        self.assertNotEqual(s.to_bytes(), bytes(1024))
        s.clear()
        self.assertEqual(s.to_bytes(), bytes(1024))

    def test_fill_and_shapes(self):
        self.assertEqual(Screen().fill(1).to_bytes(), b"\xff" * 1024)
        s = Screen().rect(0, 0, 127, 63).pixel(5, 5)
        f = s.to_bytes()
        self.assertEqual((f[0], f[127]), (255, 255))               # 左右边框：第 0 页的第 0、127 列 8 个像素全亮
        self.assertEqual(f[5] & 0x20, 0x20)                        # (5,5) 亮：第 5 列的 bit5
        s.fill(0)
        self.assertEqual(s.to_bytes(), bytes(1024))

    def test_threshold(self):
        s = Screen()
        s.draw.point((3, 3), fill=99)
        self.assertEqual(s.to_bytes()[3], 0)
        s.draw.point((3, 3), fill=100)
        self.assertEqual(s.to_bytes()[3], 8)

    def test_image_fit(self):
        s = Screen().image(Image.new("L", (256, 128), 255))        # 太大：缩到恰好放下
        self.assertEqual(s.to_bytes(), b"\xff" * 1024)
        s = Screen().image(Image.new("L", (10, 10), 255))          # 小图原样贴在左上角
        f = s.to_bytes()
        self.assertEqual(f[:10], b"\xff" * 10)
        self.assertEqual(f[10:128], bytes(118))
        s = Screen().image(Image.new("L", (40, 40), 255), width=20)
        self.assertEqual(sum(b != 0 for b in s.to_bytes()[0:20]), 20)   # 等比缩成 20×20

    def test_from_frame_and_image(self):
        f = bytes(random.Random(3).randrange(256) for _ in range(1024))
        self.assertEqual(Screen.from_frame(f).to_bytes(), f)
        img = frame_to_image(f)
        self.assertEqual((img.size, img.mode), ((128, 64), "1"))
        with tempfile.TemporaryDirectory() as d:
            p = Screen().text("OK").save(os.path.join(d, "x.png"))
            self.assertGreater(os.path.getsize(p), 0)

    def test_missing_font_file(self):
        from aimika_bridge.errors import Aimika_bridgeError
        with self.assertRaises(Aimika_bridgeError):
            Screen().text("x", font="/no/such/font.ttf")


if __name__ == "__main__":
    unittest.main()
