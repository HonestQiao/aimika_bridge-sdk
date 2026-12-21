"""RTTTL 铃声文本 → 音符表 → 固件的旋律格式。

RTTTL（Ring Tone Text Transfer Language）是诺基亚时代的铃声格式：``名字:默认参数:音符,音符,...``。
每个音符写成 ``[时值]音名[#|b][八度][.]``，例如 ``c``（默认时值的 C，默认八度）、``2g5``（二分音符的 G5）、
``8e5.``（附点八分音符的 E5）、``p`` / ``2p``（休止）。
示例：``twinkle:d=4,o=6,b=100:c,c,g5,g5,a5,a5,2g5``
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

_SEMI = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_NOTE = re.compile(r"^(\d{1,2})?([a-gA-G])([#b]?)(\d)?(\.{1,2})?$")     # [时值]音名[升降号][八度][附点]
_REST = re.compile(r"^(\d{1,2})?[pP](\.{1,2})?$")                       # [时值]p[附点]
_DOTS = {0: 1.0, 1: 1.5, 2: 1.75}
_DURATIONS = (1, 2, 4, 8, 16, 32, 64)


def midi_hz(midi: int) -> float:
    """MIDI 音高号 → 频率（A4 = 69 = 440Hz）。"""
    return 440.0 * 2 ** ((midi - 69) / 12)


@dataclass
class Note:
    hz: int          # 0 表示休止
    ms: int


@dataclass
class Tune:
    title: str
    bpm: int
    notes: list[Note] = field(default_factory=list)

    @property
    def duration_ms(self) -> int:
        return sum(n.ms for n in self.notes)

    @property
    def beats(self) -> float:
        return self.duration_ms / (60000.0 / self.bpm)


def parse_rtttl(text: str) -> Tune:
    """解析 RTTTL。出错抛 ValueError，错误信息里带出错的那一段。"""
    parts = [p.strip() for p in text.strip().split(":")]
    if len(parts) != 3:
        raise ValueError("RTTTL 应为三段：名字:默认参数:音符列表")
    title, defaults, body = parts
    d_dur, octave, bpm = 4, 6, 63                      # 格式规定的默认值
    for item in defaults.split(","):
        item = item.strip()
        if not item:
            continue
        k, sep, v = item.partition("=")
        if not sep or not v.strip().isdigit():
            raise ValueError(f"默认参数看不懂：{item!r}")
        if k.strip().lower() == "d":
            d_dur = int(v)
        elif k.strip().lower() == "o":
            octave = int(v)
        elif k.strip().lower() == "b":
            bpm = int(v)
        else:
            raise ValueError(f"不认识的默认参数：{item!r}")
    if d_dur not in _DURATIONS or not 1 <= octave <= 9 or not 10 <= bpm <= 2000:
        raise ValueError(f"默认参数超出范围：{defaults!r}")
    quarter_ms = 60000.0 / bpm                         # 一个四分音符的毫秒数
    notes: list[Note] = []
    for tok in body.split(","):
        tok = tok.strip()
        if not tok:
            continue

        def length(dur_s, dots) -> int:
            dur = int(dur_s) if dur_s else d_dur      # 时值 4 = 四分音符，2 = 二分，8 = 八分……
            if dur not in _DURATIONS:
                raise ValueError(f"音符时值不对：{tok!r}")
            return int(round(quarter_ms * 4 / dur * _DOTS[len(dots or "")]))

        mr = _REST.match(tok)
        if mr:
            notes.append(Note(0, length(*mr.groups())))
            continue
        m = _NOTE.match(tok)
        if not m:
            raise ValueError(f"音符看不懂：{tok!r}")
        dur_s, name, acc, oct_s, dots = m.groups()
        semi = _SEMI[name.lower()] + (1 if acc == "#" else -1 if acc == "b" else 0)
        octv = int(oct_s) if oct_s else octave
        if not 1 <= octv <= 9:
            raise ValueError(f"音高超出范围：{tok!r}")
        notes.append(Note(int(round(midi_hz(12 * (octv + 1) + semi))), length(dur_s, dots)))
    if not notes:
        raise ValueError("一个音符都没有")
    return Tune(title or "untitled", bpm, notes)


def melody_bytes(notes, gate: float = 0.9, min_hz: int | None = None, max_hz: int | None = None) -> bytes:
    """[(频率, 毫秒), ...] → 固件旋律格式（每音符 4 字节：uint16 频率 + uint16 毫秒，小端）。

    gate：每个音符实际发声占时值的比例，其余为休止，这样连着两个同音也分得开。
    min_hz/max_hz：超出发声范围的音按八度上下挪（扬声器发不出 490Hz 以下的声音，低音就抬高八度）。"""
    out = bytearray()
    for hz, ms in notes:
        hz, ms = int(hz), int(ms)
        if not 0 <= ms <= 65535:
            raise ValueError(f"音符时值超出范围：{ms}ms")
        if hz:
            while min_hz is not None and hz < min_hz:
                hz *= 2
            while max_hz is not None and hz > max_hz:
                hz //= 2
            if not 1 <= hz <= 65535:
                raise ValueError(f"音符频率超出范围：{hz}Hz")
            on = max(1, min(ms, round(ms * gate)))
            if ms - on < 10:
                on = ms                               # 零头太短就省掉间隔，音符补足整拍，总时长不变
                out += struct.pack("<HH", hz, on)
            else:
                out += struct.pack("<HH", hz, on)
                out += struct.pack("<HH", 0, ms - on)
        else:
            out += struct.pack("<HH", 0, ms)
    return bytes(out)


def transpose(notes, semitones: int):
    """整体移调（半音数）。"""
    return [(int(round(hz * 2 ** (semitones / 12))) if hz else 0, ms) for hz, ms in notes]


def tune_notes(tune: Tune):
    return [(n.hz, n.ms) for n in tune.notes]
