"""找系统里能显示中文的字体。macOS / Windows / Linux 各有一串候选，逐个试。"""

from __future__ import annotations

import functools
import os
import sys

from PIL import ImageFont

from .errors import Aimika_bridgeError

_MISSING = ("\u0378", "\uffff", "\U0010ffff")     # 没有字形的码位：渲染出来就是"豆腐块"
_TEST = "中"
_CJK = "中文测试"


@functools.lru_cache(maxsize=64)
def _truetype(path: str, size: int, index: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size, index=index)


def has_glyph(font, ch: str) -> bool:
    """能画出来的样子和"豆腐块"不一样，就算有这个字。"""
    def mask(c):
        return bytes(font.getmask(c, mode="L"))

    try:
        m = mask(ch)
    except (OSError, ValueError):
        return False
    return all(m != mask(x) for x in _MISSING)


def candidates() -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    env = os.environ.get("AIMIKA_BRIDGE_FONT")
    if env:
        out.append((env, 0))
    if sys.platform == "darwin":
        out += [
            ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
            ("/System/Library/Fonts/PingFang.ttc", 0),
            ("/System/Library/Fonts/STHeiti Medium.ttc", 1),
            ("/System/Library/Fonts/Supplemental/STHeiti Medium.ttc", 1),
            ("/System/Library/Fonts/Supplemental/Songti.ttc", 0),
            ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
            ("/Library/Fonts/Arial Unicode.ttf", 0),
        ]
    elif sys.platform == "win32":
        fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        out += [(os.path.join(fdir, n), 0) for n in
                ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc", "simhei.ttf", "Deng.ttf", "simsun.ttc", "msjh.ttc")]
    else:
        out += [(p, 0) for p in (
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
            "/usr/share/fonts/truetype/droid/DroidSansFallback.ttf",
            "/usr/share/fonts/X11/misc/unifont.ttf",
        )]
    return [(p, i) for p, i in out if os.path.exists(p)]


@functools.lru_cache(maxsize=16)
def _cjk_font_path() -> tuple[str, int] | None:
    for path, index in candidates():
        try:
            f = _truetype(path, 16, index)
        except (OSError, ValueError):
            continue
        if has_glyph(f, _TEST):
            return path, index
    return None


def load_font(size: int = 16, name: str | None = None):
    """name 可以是字体文件路径，或者操作系统认识的字体名；不给就找一个带中文的系统字体。
    实在找不到中文字体就用 Pillow 自带的（只有英文）。"""
    size = max(6, int(size))
    if name:
        try:
            return ImageFont.truetype(name, size)
        except OSError as e:
            raise Aimika_bridgeError(f"找不到字体 {name!r}（填字体文件的路径试试）") from e
    found = _cjk_font_path()
    if found:
        return _truetype(found[0], size, found[1])
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                                # 旧版 Pillow 没有,size 参数
        return ImageFont.load_default()


def font_name(font) -> str:
    try:
        return f"{font.getname()[0]} {font.size}px"
    except (AttributeError, OSError):
        return "Pillow 默认字体"
