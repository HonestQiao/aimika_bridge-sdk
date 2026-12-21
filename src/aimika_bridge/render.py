"""OLED 画面：在电脑上用 Pillow 画，再打包成固件要的 1024 字节。

固件要的格式（与屏的页寻址一致）：8 页 × 128 列，每字节是一列里纵向 8 个像素，低位在上。
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from .consts import OLED_HEIGHT, OLED_WIDTH


def pack(pixels: bytes) -> bytes:
    """8192 字节（每字节一个像素，非 0 为亮，行优先）→ 1024 字节页格式。"""
    if len(pixels) != OLED_WIDTH * OLED_HEIGHT:
        raise ValueError("像素数据应为 128×64 字节")
    out = bytearray(1024)
    for page in range(8):
        base = page * 128
        for dy in range(8):
            row = (page * 8 + dy) * 128
            bit = 1 << dy
            for x in range(128):
                if pixels[row + x]:
                    out[base + x] |= bit
    return bytes(out)


def unpack(frame: bytes) -> bytes:
    """页格式 → 8192 字节（亮 = 255）。"""
    if len(frame) != 1024:
        raise ValueError("帧应为 1024 字节")
    px = bytearray(8192)
    for page in range(8):
        for x in range(128):
            b = frame[page * 128 + x]
            if b:
                for dy in range(8):
                    if b >> dy & 1:
                        px[(page * 8 + dy) * 128 + x] = 255
    return bytes(px)


def frame_to_image(frame: bytes) -> Image.Image:
    """1024 字节的帧 → 128×64 的黑白图（可以 .save() 成 PNG 看一眼）。"""
    return Image.frombytes("L", (OLED_WIDTH, OLED_HEIGHT), unpack(frame)).convert("1")


def _dither(dither: bool):
    return Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE


class Screen:
    """128×64 的画布。画完交给 Oled.show()。``draw`` 是 Pillow 的 ImageDraw，什么图形都能画。"""

    def __init__(self, threshold: int = 100):
        self.img = Image.new("L", (OLED_WIDTH, OLED_HEIGHT), 0)
        self.draw = ImageDraw.Draw(self.img)
        self.threshold = threshold       # 灰度 ≥ 这个值的像素点亮；调低笔画变粗，调高变细

    @classmethod
    def from_frame(cls, frame: bytes, threshold: int = 100) -> "Screen":
        s = cls(threshold)
        s.img = Image.frombytes("L", (OLED_WIDTH, OLED_HEIGHT), unpack(frame))
        s.draw = ImageDraw.Draw(s.img)
        return s

    def clear(self) -> "Screen":
        self.draw.rectangle((0, 0, OLED_WIDTH - 1, OLED_HEIGHT - 1), fill=0)
        return self

    def text(self, text, x: int = 0, y: int = 0, size: int = 16, font=None, spacing: int = 4) -> "Screen":
        """写字（中文自动找系统字体，换行符有效）。size 是字高像素；font 可指定字体文件路径。"""
        from .fonts import load_font
        self.draw.multiline_text((x, y), str(text), fill=255, font=load_font(size, font), spacing=spacing)
        return self

    def image(self, source, x: int = 0, y: int = 0, width: int | None = None, height: int | None = None,
              dither: bool = True) -> "Screen":
        """贴图。source 是图片路径或 Pillow Image。给 width/height 就等比缩放到恰好放下；都不给时原样贴，超出 128×64 自动缩小。"""
        img = source if isinstance(source, Image.Image) else Image.open(source)
        img.load()
        max_w, max_h = width, height
        if width is None and height is None and (img.width > OLED_WIDTH or img.height > OLED_HEIGHT):
            max_w, max_h = OLED_WIDTH, OLED_HEIGHT      # 比屏幕大：等比缩到恰好放下
        if max_w or max_h:
            scale = min((max_w or img.width) / img.width, (max_h or img.height) / img.height)
            if scale != 1:
                img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
        bits = img.convert("L").convert("1", dither=_dither(dither))
        self.img.paste(bits, (int(x), int(y)))
        return self

    def fill(self, value: int = 255) -> "Screen":
        self.draw.rectangle((0, 0, OLED_WIDTH - 1, OLED_HEIGHT - 1), fill=255 if value else 0)
        return self

    def pixel(self, x: int, y: int, value: int = 1) -> "Screen":
        self.draw.point((int(x), int(y)), fill=255 if value else 0)
        return self

    def rect(self, x0: int, y0: int, x1: int, y1: int, fill=None, outline=255) -> "Screen":
        self.draw.rectangle((x0, y0, x1, y1), fill=(255 if fill else 0) if fill is not None else None,
                            outline=255 if outline else None)
        return self

    def line(self, points, fill=255) -> "Screen":
        self.draw.line(points, fill=255 if fill else 0)
        return self

    def to_bytes(self) -> bytes:
        lut = [255 if v >= self.threshold else 0 for v in range(256)]
        return pack(self.img.point(lut).tobytes())

    def to_image(self) -> Image.Image:
        return frame_to_image(self.to_bytes())

    def save(self, path) -> str:
        self.to_image().save(path)
        return str(path)
