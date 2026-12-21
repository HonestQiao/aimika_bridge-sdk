import struct
import unittest

import helpers  # noqa: F401
from aimika_bridge import songs
from aimika_bridge.rtttl import melody_bytes, midi_hz, parse_rtttl, transpose, tune_notes


def items(data: bytes):
    return [struct.unpack_from("<HH", data, i) for i in range(0, len(data), 4)]


class TestParse(unittest.TestCase):
    def test_twinkle(self):
        t = parse_rtttl("twinkle:d=4,o=6,b=100:c,c,g5,g5,a5,a5,2g5")
        self.assertEqual((t.title, t.bpm), ("twinkle", 100))
        self.assertEqual([n.hz for n in t.notes], [1047, 1047, 784, 784, 880, 880, 784])
        self.assertEqual([n.ms for n in t.notes], [600] * 6 + [1200])
        self.assertEqual(t.beats, 8)

    def test_format_defaults(self):
        t = parse_rtttl("x::c")
        self.assertEqual((t.title, t.notes[0].hz, t.notes[0].ms), ("x", 1047, 952))   # 格式规定的默认 o=6、b=63、d=4

    def test_duration_prefix_octave_suffix(self):
        t = parse_rtttl("t:d=8,o=5,b=120:c,4d,e,p,2f")
        self.assertEqual([n.ms for n in t.notes], [250, 500, 250, 250, 1000])
        self.assertEqual([n.hz for n in t.notes], [523, 587, 659, 0, 698])

    def test_dotted_and_rests(self):
        t = parse_rtttl("t:d=4,o=5,b=120:e5.,8d,2p,p,4c.")
        self.assertEqual([n.ms for n in t.notes], [750, 250, 1000, 500, 750])
        self.assertEqual([n.hz for n in t.notes][2:4], [0, 0])

    def test_accidentals(self):
        t = parse_rtttl("t:d=4,o=4,b=120:a#4,bb4,f#5,c")
        self.assertEqual([n.hz for n in t.notes], [466, 466, 740, 262])

    def test_errors(self):
        for bad in ("nocolons", "a:b:c:d", "t:d=3,o=5,b=120:c", "t:d=4,o=5,b=120:8x", "t:d=4,o=5,b=120:",
                    "t:d=4,o=5,b=120:e5..5", "t:x=4:o=5:c", "t:d=4,o=5,b=120:e10", "t:d=4,o=5,b=120:c5.5",
                    "t:d=4,o=5,b=120:4.c", "t:d=4,o=5,b=120:e,8", "t:d=4,o=5,b=0:c", "t:d=4,o=5,b=120:h"):
            with self.assertRaises(ValueError, msg=bad):
                parse_rtttl(bad)

    def test_builtin_songs(self):
        want = {"小星星": (48.0, 42, 28.8), "两只老虎": (32.0, 32, 17.8), "欢乐颂": (32.0, 30, 17.1), "生日歌": (33.0, 30, 16.5)}
        for name, text in songs.SONGS.items():
            t = parse_rtttl(text)
            beats, count, secs = want[name]
            self.assertAlmostEqual(t.beats, beats, delta=0.05, msg=name)   # 拍数对得上，说明时值和附点没写错
            self.assertEqual(len(t.notes), count, name)
            self.assertAlmostEqual(t.duration_ms / 1000, secs, delta=0.3, msg=name)
            self.assertTrue(all(30 <= n.hz <= 10000 for n in t.notes if n.hz), name)

    def test_midi_hz(self):
        self.assertAlmostEqual(midi_hz(69), 440.0)
        self.assertAlmostEqual(midi_hz(60), 261.6, places=1)


class TestMelodyBytes(unittest.TestCase):
    def test_gate_makes_a_gap(self):
        self.assertEqual(items(melody_bytes([(1000, 100)])), [(1000, 90), (0, 10)])
        self.assertEqual(items(melody_bytes([(1000, 100)], gate=1.0)), [(1000, 100)])
        self.assertEqual(items(melody_bytes([(1000, 30)])), [(1000, 30)])      # 零头太短：不插休止，音符补足，总时长不变

    def test_rests_pass_through(self):
        self.assertEqual(items(melody_bytes([(0, 500)])), [(0, 500)])

    def test_octave_shift_into_range(self):
        data = melody_bytes([(392, 100), (784, 100), (15000, 100)], min_hz=490, max_hz=10000)
        self.assertEqual([hz for hz, _ in items(data) if hz], [784, 784, 7500])

    def test_errors(self):
        with self.assertRaises(ValueError):
            melody_bytes([(1000, 70000)])
        with self.assertRaises(ValueError):
            melody_bytes([(1000, 100)], min_hz=70000)

    def test_transpose(self):
        self.assertEqual([round(hz) for hz, _ in transpose([(440, 100), (0, 50)], 12)], [880, 0])

    def test_tune_notes(self):
        self.assertEqual(tune_notes(parse_rtttl("t:d=4,o=5,b=120:c,p")), [(523, 500), (0, 500)])


class TestLookup(unittest.TestCase):
    def test_lookup(self):
        self.assertEqual(songs.lookup("小星星"), songs.SONGS["小星星"])
        self.assertEqual(songs.lookup("Twinkle"), songs.SONGS["小星星"])
        self.assertEqual(songs.lookup("a:d=4,o=5,b=120:c"), "a:d=4,o=5,b=120:c")   # 本来就是 RTTTL
        with self.assertRaises(KeyError):
            songs.lookup("没有这首歌")


if __name__ == "__main__":
    unittest.main()
