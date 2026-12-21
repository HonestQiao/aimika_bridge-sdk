"""设备对象：LED、OLED、按键、蜂鸣器、扬声器、马达、红外。它们只调用 Bridge，不碰串口。"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager

from PIL import Image

from .consts import BUTTON_BITS, BUTTON_ORDER, LED_MAX, MOTOR_MAX_MS, SPEAKER_DUTY_MAX, TONE_MAX_MS
from .irdecode import EdgeUnwrapper, decode_edges
from .render import Screen, frame_to_image
from .rtttl import melody_bytes, parse_rtttl, tune_notes
from . import songs

MAX_NOTES = 256


class Led:
    """板上的 LED1（低电平点亮，固件里已经处理了极性）。"""

    def __init__(self, board):
        self._b = board

    def on(self) -> None:
        self._b.led(0)

    def off(self) -> None:
        self._b.led(LED_MAX)

    def level(self, value: float) -> None:
        """亮度 0（灭）– 1（最亮）。"""
        v = min(1.0, max(0.0, float(value)))
        self._b.led(LED_MAX - round(v * LED_MAX))

    def blink(self, period_ms: int = 500) -> None:
        """每个周期亮 50ms（固件开机后就是这样每秒闪一下）。0 关闭。"""
        self._b.led_blink(period_ms)

    def raw(self, value: int) -> None:
        """直接给固件的值：0 最亮，1023 灭。"""
        self._b.led(value)


class Oled:
    """128×64 的 OLED。先在 ``screen`` 上画，再 ``show()``。"""

    width = 128
    height = 64

    def __init__(self, board, threshold: int = 100):
        self._b = board
        self.screen = Screen(threshold)
        self._shown: bytes | None = None
        self._inited = False

    def _ensure(self) -> None:
        if not self._inited:
            self._b.oled_init()                  # 复位屏并初始化：清掉上电以来可能留下的任何状态
            self._inited = True
            self._shown = bytes(1024)

    # ---- 画（都返回 self，可以连着写）
    def text(self, text, x: int = 0, y: int = 0, size: int = 16, font=None, spacing: int = 4) -> "Oled":
        self.screen.text(text, x, y, size, font, spacing)
        return self

    def image(self, source, x: int = 0, y: int = 0, width=None, height=None, dither: bool = True) -> "Oled":
        self.screen.image(source, x, y, width, height, dither)
        return self

    def clear(self) -> "Oled":
        self.screen.clear()
        return self

    def fill(self, value: int = 1) -> "Oled":
        self.screen.fill(value)
        return self

    def pixel(self, x: int, y: int, value: int = 1) -> "Oled":
        self.screen.pixel(x, y, value)
        return self

    def rect(self, x0: int, y0: int, x1: int, y1: int, fill=None, outline=1) -> "Oled":
        self.screen.rect(x0, y0, x1, y1, fill, outline)
        return self

    def line(self, points, fill=1) -> "Oled":
        self.screen.line(points, fill)
        return self

    @property
    def draw(self):
        """Pillow 的 ImageDraw：圆、弧、多边形……都能画。"""
        return self.screen.draw

    @property
    def img(self):
        """Pillow 的画布（128×64 灰度图）。"""
        return self.screen.img

    # ---- 送屏
    def show(self, force: bool = False) -> "Oled":
        """把画布送到屏上。只有一两页变了就只发那几页；变动超过 4 页发整帧。"""
        self._ensure()
        data = self.screen.to_bytes()
        if force or self._shown is None:
            self._b.oled_frame(data)
        else:
            old = self._shown
            dirty = [p for p in range(8) if data[p * 128:(p + 1) * 128] != old[p * 128:(p + 1) * 128]]
            if not dirty:
                return self
            if len(dirty) > 4:
                self._b.oled_frame(data)
            else:
                for p in dirty:
                    self._b.oled_page(p, data[p * 128:(p + 1) * 128])
        self._shown = data
        return self

    def display(self, on: bool) -> None:
        self._b.oled_display(on)

    def on(self) -> None:
        self.display(True)

    def off(self) -> None:
        self.display(False)

    def contrast(self, value: int) -> None:
        """0–255，上电默认 0x7F。"""
        self._b.oled_contrast(value)

    def invert(self, on: bool = True) -> None:
        self._b.oled_invert(on)

    def save(self, path, scale: int = 4) -> str:
        """把画布存成 PNG（放大 scale 倍），先看看会显示成什么样。"""
        img = self.screen.to_image()
        img.resize((self.width * scale, self.height * scale), Image.Resampling.NEAREST).save(path)
        return str(path)

    def snapshot(self):
        """屏上现在应该显示的内容（上一次 show() 送出去的）。"""
        if self._shown is None:
            return Image.new("1", (self.width, self.height), 0)
        return frame_to_image(self._shown)


class Buttons:
    """五向键 + RA1 上的那个键。名字：up down left right ok reset。"""

    def __init__(self, board):
        self._b = board

    def _names(self, keys) -> list[str]:
        if keys is None:
            return list(BUTTON_ORDER)
        if isinstance(keys, str):
            keys = (keys,)
        for k in keys:
            if k not in BUTTON_BITS:
                raise ValueError(f"没有叫 {k!r} 的按键，只有 {', '.join(BUTTON_ORDER)}")
        return list(keys)

    def state(self) -> dict[str, bool]:
        """此刻每个键是否按着。"""
        cur, _, _ = self._b.keys()
        return {n: bool(cur & b) for n, b in BUTTON_BITS.items()}

    def pressed(self) -> tuple[str, ...]:
        cur, _, _ = self._b.keys()
        return tuple(n for n in BUTTON_ORDER if cur & BUTTON_BITS[n])

    def events(self) -> list[tuple[str, str]]:
        """自上次读取以来发生过的按键事件：[(名字, "press" | "release"), ...]（固件里锁存，不会漏掉很快的一下）。"""
        _, pr, rl = self._b.keys()
        return [(n, "press") for n in BUTTON_ORDER if pr & BUTTON_BITS[n]] + \
               [(n, "release") for n in BUTTON_ORDER if rl & BUTTON_BITS[n]]

    def wait(self, keys=None, timeout: float | None = None, poll: float = 0.02) -> str | None:
        """等某个键被按下，返回键名；超时返回 None。keys 可以是一个名字或一组名字，省略表示任意键。"""
        wanted = self._names(keys)
        end = None if timeout is None else time.monotonic() + timeout
        latched = True                                  # 固件支持按下锁存
        while True:
            cur, pr, _ = self._b.keys()
            for n in wanted:
                hit = pr & BUTTON_BITS[n] if latched else cur & BUTTON_BITS[n]
                if hit:
                    return n
            if end is not None and time.monotonic() >= end:
                return None
            time.sleep(poll)

    def wait_release(self, keys=None, timeout: float | None = None, poll: float = 0.02) -> str | None:
        """等某个键松开，返回键名；超时返回 None。"""
        wanted = self._names(keys)
        end = None if timeout is None else time.monotonic() + timeout
        latched = True
        while True:
            cur, _, rl = self._b.keys()
            for n in wanted:
                if (rl & BUTTON_BITS[n]) if latched else not cur & BUTTON_BITS[n]:
                    return n
            if end is not None and time.monotonic() >= end:
                return None
            time.sleep(poll)


class _Sounding:
    """``with buzzer.tone(1000):`` 离开 with 时自动停。"""

    def __init__(self, audio: "Audio"):
        self.audio = audio

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.audio.stop()
        return False


class Audio:
    """一路声音输出（蜂鸣器或扬声器）。时序由固件负责：发一条命令，固件自己响够时间。"""

    default_hz = 1000

    def __init__(self, board, dev: int, hz_range: tuple[int, int]):
        self._b = board
        self.dev = dev
        self.hz_range = hz_range

    def _hz(self, hz: int) -> int:
        hz = int(hz)
        lo, hi = self.hz_range
        if not lo <= hz <= hi:
            raise ValueError(f"这一路的频率范围是 {lo}–{hi}Hz（收到 {hz}Hz）")
        return hz

    def tone(self, hz: int, ms: int = 0, duty: int | None = None) -> _Sounding:
        """响 hz 频率 ms 毫秒；ms=0 一直响到 stop()。duty 是占空比 %（扬声器封顶 10%）。"""
        hz = self._hz(hz)
        ms = int(ms)
        if not 0 <= ms <= TONE_MAX_MS:
            raise ValueError(f"时长 0–{TONE_MAX_MS} 毫秒")
        if duty is not None:
            duty = int(duty)
            cap = SPEAKER_DUTY_MAX if self.dev == 2 else 100
            if not 0 <= duty <= cap:
                raise ValueError(f"占空比 0–{cap}%")
        self._b.tone(self.dev, hz, ms, duty)
        return _Sounding(self)

    def beep(self, hz: int | None = None, ms: int = 200) -> None:
        """短促地响一下。"""
        self.tone(self.default_hz if hz is None else hz, ms)

    def stop(self) -> None:
        """停这一路的声音（不打断另一路，也不打断正在放的旋律）。"""
        self._b.tone(self.dev, 0, 0)

    def melody(self, notes, gate: float = 0.9, wait: bool = False) -> float:
        """播放一段旋律：[(频率, 毫秒), ...]，频率 0 是休止。超出范围的音自动挪八度。
        返回总时长（秒）。旋律在固件里跑，电脑这边可以去做别的事。"""
        data = melody_bytes(notes, gate, *self.hz_range)
        if len(data) > MAX_NOTES * 4:
            raise ValueError(f"旋律最多 {MAX_NOTES} 个音符")
        self._b.melody(self.dev, data)
        total_ms = sum(ms for _, ms in _iter_notes(data))
        if wait:
            self.wait()
        return total_ms / 1000.0

    def play(self, song: str, gate: float = 0.9, wait: bool = False, semitones: int = 0) -> float:
        """放一首 RTTTL 曲子：歌名（见 aimika_bridge.songs.SONGS）、RTTTL 文本，或 .rtttl 文件路径。"""
        if ":" in song:
            text = song
        elif os.path.isfile(song):
            with open(song, encoding="utf-8") as f:
                text = f.read()
        else:
            text = songs.lookup(song)
        tune = parse_rtttl(text)
        notes = tune_notes(tune)
        if semitones:
            notes = [(int(round(hz * 2 ** (semitones / 12))) if hz else 0, ms) for hz, ms in notes]
        return self.melody(notes, gate, wait)

    def wait(self, timeout: float | None = None) -> bool:
        """等旋律放完。返回是否在 timeout 秒内放完。"""
        end = None if timeout is None else time.monotonic() + timeout
        while not self._b.melody_status()["done"]:
            if end is not None and time.monotonic() >= end:
                return False
            time.sleep(0.05)
        return True

    @property
    def playing(self) -> bool:
        return not self._b.melody_status()["done"]

    def measure(self) -> dict[str, int]:
        """让固件实测这一路正在发出的频率（量扬声器时蜂鸣器必须安静）。"""
        return self._b.tone_measure(self.dev)


def _iter_notes(data: bytes):
    for i in range(0, len(data), 4):
        yield int.from_bytes(data[i:i + 2], "little"), int.from_bytes(data[i + 2:i + 4], "little")


class Motor:
    """振动马达。单次最长 2 秒，到点自动停。"""

    def __init__(self, board):
        self._b = board

    def run(self, ms: int = 1000) -> None:
        ms = int(ms)
        if not 0 < ms <= MOTOR_MAX_MS:
            raise ValueError(f"时长 1–{MOTOR_MAX_MS} 毫秒")
        self._b.motor(ms)

    def stop(self) -> None:
        self._b.motor(0)

    @contextmanager
    def on(self):
        """``with motor.on():`` 期间一直震（最长 2 秒），离开时停。"""
        self.run(MOTOR_MAX_MS)
        try:
            yield self
        finally:
            self.stop()


class Ir:
    """红外接收头（NEC 协议）。"""

    def __init__(self, board):
        self._b = board

    def _collect(self, seconds: float | None, stop_on_frame: bool):
        """IRSTART 之后反复 IRREAD，直到收满 seconds 秒或（stop_on_frame 时）解出一帧。"""
        self._b.ir_start()
        bits = 32
        unw = EdgeUnwrapper()
        edges: list[tuple[float, int]] = []
        frames: list[tuple[int | None, int | None, bool]] = []
        end = None if seconds is None else time.monotonic() + seconds
        while True:
            raw, dropped = self._b.ir_read()       # dropped 是本次 IRSTART 以来因缓冲满而丢的边沿数
            if dropped:
                raise RuntimeError(f"红外缓冲溢出，丢了 {dropped} 个边沿：遥控器离板子太近或环境光太强")
            if raw:
                edges += [(t * 0.5, lv) for t, lv in unw.feed(raw, bits)]   # 0.5µs 拍 → 微秒
                frames = decode_edges(edges)
                if stop_on_frame and any(not rep for _, _, rep in frames):
                    return frames
            else:
                time.sleep(0.005)                   # 没动静时歇一下；一有边沿就连续读
            if end is not None and time.monotonic() >= end:
                return frames

    def capture(self, seconds: float = 3.0) -> list[tuple[int | None, int | None, bool]]:
        """收 seconds 秒，返回 [(地址, 命令, 是否重复码), ...]。"""
        return self._collect(seconds, False)

    def wait(self, timeout: float = 5.0) -> tuple[int, int] | None:
        """等遥控器按一下，返回 (地址, 命令)；超时返回 None。"""
        for addr, cmd, rep in self._collect(timeout, True):
            if not rep:
                return addr, cmd
        return None
