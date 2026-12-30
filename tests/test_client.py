import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import helpers  # noqa: F401
from aimika_bridge import Aimika_bridge
from aimika_bridge.errors import Aimika_bridgeCommandError


def later(fn, delay=0.1):
    t = threading.Timer(delay, fn)
    t.daemon = True
    t.start()
    return t


class TestAimika_bridgeSim(unittest.TestCase):
    def setUp(self):
        self.b = Aimika_bridge(simulate=True).connect()
        self.sim = self.b.sim
        self.written = []                                      # 记下发给"固件"的每一个字节块
        orig = self.b.proto.link.write
        self.b.proto.link.write = lambda data: (self.written.append(bytes(data)), orig(data))

    def tearDown(self):
        self.b.close()

    def test_info(self):
        self.assertEqual(self.b.info["proto"], 1)
        self.assertEqual(self.b.info["boot"], "direct")
        self.assertEqual(self.b.info["devices"][0], 0x10)
        self.assertIn("模拟器", repr(self.b))
        self.assertTrue(self.b.connected)
        self.assertEqual(self.b.fw_version, self.b.info["fw"])
        self.b.close()
        self.assertFalse(self.b.connected)
        self.assertEqual(repr(self.b), "<Aimika_bridge 未连接>")

    def test_led(self):
        self.b.led.level(0.5)
        self.assertEqual(self.sim.led_value, 511)              # 1023 − round(0.5 × 1023)
        self.b.led.on()
        self.assertEqual(self.sim.led_value, 0)
        self.b.led.off()
        self.assertEqual(self.sim.led_value, 1023)
        self.b.led.level(7)                                   # 超出范围就夹到边界
        self.assertEqual(self.sim.led_value, 0)
        self.b.led.blink(300)
        self.assertEqual(self.sim.blink_period, 300)
        with self.assertRaises(ValueError):
            self.b.board.led(2000)

    def test_oled_show(self):
        o = self.b.oled
        o.text("Hi", size=20).show()
        self.assertEqual(bytes(self.sim.frame), o.screen.to_bytes())
        self.assertNotEqual(bytes(self.sim.frame), bytes(1024))
        n = self.b.proto.stats["commands"]
        o.show()                                               # 没有变化：什么都不发
        self.assertEqual(self.b.proto.stats["commands"], n)
        n = len(self.written)
        o.text("second line", y=30).show()                     # 变动不超过 4 页：只发那几页
        kinds = {w.split()[0] for w in self.written[n:] if w[:1] not in (b"\n",)}
        self.assertIn(b"OLEDPAGE", kinds)
        self.assertNotIn(b"OLEDFRAME", kinds)
        self.assertEqual(bytes(self.sim.frame), o.screen.to_bytes())
        o.clear().show()
        self.assertEqual(bytes(self.sim.frame), bytes(1024))
        with self.assertRaises(ValueError):
            self.b.board.oled_page(8, bytes(128))

    def test_oled_helpers(self):
        o = self.b.oled
        o.rect(0, 0, 20, 10, outline=1).pixel(40, 40).line([(0, 0), (5, 5)])
        o.fill().show()
        self.assertEqual(bytes(self.sim.frame), b"\xff" * 1024)
        self.assertEqual(o.snapshot().size, (128, 64))
        with tempfile.TemporaryDirectory() as d:
            p = o.save(os.path.join(d, "x.png"))
            self.assertGreater(os.path.getsize(p), 0)
        o.contrast(200)
        self.assertEqual(self.sim.oled_contrast, 200)
        o.invert(True)
        self.assertTrue(self.sim.oled_inverted)
        o.off()
        self.assertFalse(self.sim.oled_on)
        o.on()
        self.assertTrue(self.sim.oled_on)

    def test_buttons(self):
        later(lambda: self.sim.tap("ok", 80))
        self.assertEqual(self.b.buttons.wait(timeout=3), "ok")
        self.assertIsNone(self.b.buttons.wait(timeout=0.1))
        self.assertEqual(self.b.buttons.pressed(), ())
        later(lambda: self.sim.press("left"), 0.05)
        later(lambda: self.sim.release("left"), 0.25)
        self.assertEqual(self.b.buttons.wait_release("left", timeout=3), "left")
        self.sim.press("up")
        ev = self.b.buttons.events()
        self.assertEqual(ev, [("up", "press")])
        self.assertEqual(self.b.buttons.events(), [])          # 事件读过就清
        self.assertEqual(self.b.buttons.state()["up"], True)
        self.sim.release("up")
        self.assertEqual(self.b.buttons.events(), [("up", "release")])
        with self.assertRaises(ValueError):
            self.b.buttons.wait("nope")

    def test_audio(self):
        with self.b.buzzer.tone(1000):
            self.assertEqual(self.sim.sounding(), {1: 1000})
        self.assertEqual(self.sim.sounding(), {})
        self.b.speaker.beep(2000, 60)
        self.assertEqual(self.sim.sounding(), {2: 2000})
        self.b.speaker.stop()
        self.assertEqual(self.sim.sounding(), {})
        with self.assertRaises(ValueError):
            self.b.speaker.tone(100, 100)                      # 扬声器最低 490Hz
        with self.assertRaises(ValueError):
            self.b.buzzer.tone(1000, 100, duty=101)
        with self.assertRaises(ValueError):
            self.b.speaker.tone(1000, 100, duty=50)            # 扬声器占空比封顶 10%
        time.sleep(0.07)
        self.assertEqual(self.sim.sounding(), {})

    def test_melody_and_songs(self):
        log = self.sim.sound_log                      # (运行毫秒, 路号, 频率, 时长)；休止不记
        secs = self.b.speaker.melody([(880, 60), (0, 60)], gate=1.0, wait=True)
        self.assertAlmostEqual(secs, 0.12, places=6)
        self.assertFalse(self.b.speaker.playing)
        self.assertEqual(log[-1][1:3], (2, 880))
        secs = self.b.speaker.play("欢乐颂")
        self.assertTrue(self.b.speaker.playing)
        self.assertAlmostEqual(secs, 32 * 60000 / 112 / 1000, delta=0.4)   # 32 拍 × 每拍 536ms
        time.sleep(1.2)
        self.sim.sounding()                           # 模拟器在主机来读的时候才推进作业
        self.assertEqual(len(log), 4)                 # 前 1.2 秒里开了 3 个四分音符
        started = log[-3:]
        self.assertTrue(all(hz >= 490 for _, _, hz, _ in started))  # 扬声器范围
        self.assertLess(started[2][0] - started[1][0], 560)        # 而且是按拍子响的，不是等主机来了才一起响
        self.b.speaker.play("t:d=8,o=5,b=400:c,d,e,f", wait=True)  # 一首很短的：放完才返回
        self.assertEqual(len(log), 8)
        self.assertFalse(self.b.speaker.playing)
        with self.assertRaises(KeyError):
            self.b.speaker.play("不存在的歌")
        with self.assertRaises(ValueError):
            self.b.speaker.play("bad:d=4:o=5:c")      # RTTTL 写错

    def test_motor(self):
        self.b.motor.run(300)
        self.assertGreater(self.sim.motor_until, 0)
        with self.b.motor.on():
            self.assertNotEqual(self.sim.motor_until, 0)
        self.assertEqual(self.sim.motor_until, 0)
        with self.assertRaises(ValueError):
            self.b.motor.run(5000)
        self.b.motor.stop()

    def test_ir(self):
        later(lambda: self.sim.ir_send(0x12, 0x34, realtime=True), 0.05)
        self.assertEqual(self.b.ir.wait(timeout=3), (0x12, 0x34))
        later(lambda: self.sim.ir_send(0x00, 0x45, realtime=True), 0.1)
        self.assertEqual(self.b.ir.capture(0.5), [(0x00, 0x45, False)])  # capture 一开始会清空缓冲，所以要在收的过程中发
        self.assertEqual(self.b.ir.capture(0.05), [])

    def test_board_helpers(self):
        self.assertEqual(self.b.reset_info()["boots"], 1)
        self.assertEqual(self.b.i2c_scan(), [0x10, 0x38, 0x3C, 0x44, 0x49, 0x50, 0x57, 0x6B, 0x6F])
        self.assertTrue(self.b.board.command("PING").startswith("PONG"))
        with self.assertRaises(Aimika_bridgeCommandError) as cm:
            self.b.board.command("NOPE")
        self.assertEqual(cm.exception.code, 1)
        self.assertEqual(self.b.board.i2c_xfer(0x6B, b"\x00", 1), b"\x05")
        with self.assertRaises(Aimika_bridgeCommandError):
            self.b.board.i2c_xfer(0x20, b"\x00", 1)
        data = os.urandom(5000)
        self.b.board.sram_write(1000, data)
        self.assertEqual(self.b.board.sram_read(1000, len(data)), data)
        r = self.b.ping_ms(5)
        self.assertEqual(r["n"], 5)
        self.assertGreaterEqual(r["max"], r["min"])
        # RXCOUNT 的 total 是应答里的第一个裸数字（无 total= 前缀），别被 parse_kv 丢掉
        c = self.b.rx_counters()
        self.assertEqual(set(c), {"total", "ovr", "ferr", "tdrop", "ldrop", "pdrop"})
        self.assertGreaterEqual(c["total"], 1)
        self.assertEqual((c["ovr"], c["ferr"], c["tdrop"], c["pdrop"]), (0, 0, 0, 0))
        self.b.stop_all()
        self.assertEqual(self.sim.sounding(), {})

    def test_reset(self):
        self.b.board.reset()
        self.assertEqual(self.b.reset_info()["cause"], ["RESET-INST"])


class TestPortBusy(unittest.TestCase):
    """串口被别的程序占着时要报 Aimika_bridgePortBusy（各系统报错原文不同）。"""

    def _open_failing(self, message):
        """让 pyserial 打开串口时抛出给定的错误，然后真的去开一次串口（模拟器管不到这段，只能这样测）。"""
        import serial
        from aimika_bridge.transport import SerialLink
        link = SerialLink("/dev/cu.test", 115200)
        with mock.patch.object(serial, "Serial", side_effect=serial.SerialException(message)):
            link.open()

    def test_busy_messages(self):
        from aimika_bridge.errors import Aimika_bridgePortBusy
        for msg in ("[Errno 35] Could not exclusively lock port /dev/cu.usbmodem14201: [Errno 35] Resource temporarily unavailable",
                    "[Errno 16] could not open port /dev/ttyUSB0: [Errno 16] Device or resource busy",
                    "Port is already in exclusive use",
                    "Could not open port 'COM3': PermissionError(13, 'Access is denied.')"):
            with self.subTest(msg=msg[:30]):
                with self.assertRaises(Aimika_bridgePortBusy):
                    self._open_failing(msg)

    def test_other_errors_are_connect_errors(self):
        from aimika_bridge.errors import Aimika_bridgeConnectError
        with self.assertRaises(Aimika_bridgeConnectError) as cm:
            self._open_failing("[Errno 2] could not open port /dev/cu.nope: [Errno 2] No such file or directory")
        self.assertIn("No such file", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
