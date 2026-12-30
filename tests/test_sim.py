import unittest

import helpers  # noqa: F401
from aimika_bridge import __version__
from aimika_bridge.board import Bridge
from aimika_bridge.errors import Aimika_bridgeCommandError
from aimika_bridge.protocol import Protocol
from aimika_bridge.sim import FW_VERSION, LoopbackLink, VirtualFirmware, crc8, nec_pulses


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def make():
    clk = FakeClock()
    fw = VirtualFirmware(clock=clk)
    return clk, fw


def x(fw, line, payload=b""):
    """喂一条命令，返回应答文本（去掉 CRLF）。"""
    return fw.feed(line.encode() + b"\n" + payload).decode().strip()


class TestFirmwareCommands(unittest.TestCase):
    def setUp(self):
        self.clk, self.fw = make()

    def test_sim_version_matches_sdk(self):
        self.assertEqual(FW_VERSION, __version__)                           # 模拟器固件版本须与 SDK 版本一致

    def test_ping_hello(self):
        self.assertTrue(x(self.fw, "PING").startswith("OK PONG "))
        r = x(self.fw, "HELLO")
        self.assertIn(f"fw={FW_VERSION} proto=1 baud=115200", r)
        self.assertIn("dev=10,38,3C,44,49,50,57,6B,6F", r)
        self.assertIn("mode=USB boot=DIRECT", r)
        self.assertTrue(x(self.fw, "ping").startswith("OK PONG"))          # 不分大小写

    def test_hello_boot_mode_field(self):
        self.fw.boot_mode = "BOOTLOADER"
        self.assertIn("boot=BOOTLOADER", x(self.fw, "HELLO"))
        # SDK 解析：BOOTLOADER/DIRECT → bootloader/direct；旧固件缺字段 → None
        hdr = "AIMIKA_BRIDGE fw=1.2.0 proto=1 baud=115200 up=1 dev=10"

        class Stub:
            def __init__(self, resp):
                self.resp = resp

            def command(self, line):
                return self.resp

        for resp, want in ((hdr + " boot=BOOTLOADER", "bootloader"),
                           (hdr + " boot=DIRECT", "direct"),
                           (hdr, None)):
            self.assertEqual(Bridge(Stub(resp)).hello()["boot"], want)

    def test_empty_and_unknown(self):
        self.assertEqual(self.fw.feed(b"\n\r\n   \n"), b"")
        self.assertEqual(x(self.fw, "FROB 1"), "ERR 1 unknown")
        self.assertEqual(x(self.fw, "OLEDSTAT"), "ERR 1 unknown")          # 诊断命令在协议 1 里没有

    def test_echo(self):
        self.assertEqual(x(self.fw, "ECHO hello world"), "OK hello world")
        self.assertEqual(x(self.fw, "ECHO"), "OK")

    def test_led_blink(self):
        self.assertEqual(x(self.fw, "LED 1024"), "ERR 2 bad arg")
        self.assertEqual(x(self.fw, "LED 100"), "OK")
        self.assertEqual(self.fw.led_value, 100)
        self.assertEqual(self.fw.blink_period, 0)                         # 固件开机是 1 秒闪一次
        self.assertEqual(x(self.fw, "BLINK 250"), "OK")
        self.assertEqual((self.fw.blink_period, self.fw.led_value), (250, 1023))
        self.assertEqual(x(self.fw, "BLINK 70000"), "ERR 2 bad arg")

    def test_baud(self):
        self.assertEqual(x(self.fw, "BAUD 1234"), "ERR 2 bad baud")
        self.assertEqual(x(self.fw, "BAUD 460800"), "OK")
        self.assertEqual(self.fw.baud, 460800)

    def test_dump_and_sram(self):
        self.assertEqual(self.fw.feed(b"DUMP 5\n"), bytes(range(5)))      # 原始字节，没有换行
        self.assertEqual(x(self.fw, "DUMP 70000"), "ERR 2 bad count")
        self.assertEqual(self.fw.feed(b"SRAMW 4096 *4\n" + b"abcd"), b"OK\r\n")
        self.assertEqual(bytes(self.fw.sram[4096:4100]), b"abcd")
        self.assertEqual(self.fw.feed(b"SRAMR 4096 4\n"), b"abcd")
        self.assertEqual(x(self.fw, "SRAMR 4096 0"), "ERR 2 bad count")
        self.assertEqual(x(self.fw, "SRAMW 200000 *4"), "ERR 2 bad arg")
        self.assertEqual(x(self.fw, "SRAMW 0 *0"), "ERR 2 bad arg")
        self.assertEqual(x(self.fw, "SRAMTEST"), "OK")

    def test_keys_latch(self):
        self.assertEqual(x(self.fw, "KEYS"), "OK cur=00 press=00 rel=00")
        self.fw.press("ok")
        self.assertEqual(x(self.fw, "KEYS"), "OK cur=10 press=10 rel=00")
        self.assertEqual(x(self.fw, "KEYS"), "OK cur=10 press=00 rel=00")  # 锁存读一次就清
        self.fw.release("ok")
        self.assertEqual(x(self.fw, "KEYS"), "OK cur=00 press=00 rel=10")
        self.fw.tap("up", 50)
        self.assertEqual(x(self.fw, "KEYS"), "OK cur=01 press=01 rel=00")
        self.clk.advance(0.06)
        self.assertEqual(x(self.fw, "KEYS"), "OK cur=00 press=00 rel=01")

    def test_tone(self):
        self.assertEqual(x(self.fw, "TONE 3 440 100"), "ERR 2 bad device")
        self.assertEqual(x(self.fw, "TONE 1 10 100"), "ERR 2 bad freq")
        self.assertEqual(x(self.fw, "TONE 2 100 100"), "ERR 2 sp2 min 490")
        self.assertEqual(x(self.fw, "TONE 1 1000 70000"), "ERR 2 bad ms")
        self.assertEqual(x(self.fw, "TONE 1 1000 100 101"), "ERR 2 bad duty")
        self.assertEqual(x(self.fw, "TONE 1 1000 100"), "OK")
        self.assertEqual(x(self.fw, "TONE 2 800 0"), "OK")                 # 一直响
        self.assertEqual(self.fw.sounding(), {1: 1000, 2: 800})
        self.clk.advance(0.12)
        self.assertEqual(self.fw.sounding(), {2: 800})                      # 蜂鸣器到点自停
        self.assertEqual(x(self.fw, "TONE 2 0"), "OK")
        self.assertEqual(self.fw.sounding(), {})
        self.assertEqual(x(self.fw, "TONE 1 500 50"), "OK")
        self.assertEqual(x(self.fw, "TONE 0"), "OK")
        self.assertEqual(self.fw.sounding(), {})
        self.assertEqual(self.fw.sound_log[0], (0, 1, 1000, 100))            # (运行毫秒, 路号, 频率, 时长)

    def test_tonem(self):
        self.assertEqual(x(self.fw, "TONEM 3"), "ERR 2 bad device")
        x(self.fw, "TONE 1 1000 0")
        x(self.fw, "TONE 2 800 0")
        self.assertEqual(x(self.fw, "TONEM 2"), "ERR 9 sp1 busy")
        r = x(self.fw, "TONEM 1").split()
        self.assertEqual(r[:3], ["OK", "1000", "n=100"])

    def test_motor(self):
        self.assertEqual(x(self.fw, "MOTOR x"), "ERR 2 bad arg")
        self.assertEqual(x(self.fw, "MOTOR 5000"), "OK")                   # 固件封顶 2000
        self.assertEqual(self.fw.motor_until - self.fw.uptime_ms(), 2000)
        self.assertEqual(x(self.fw, "MOTOR 0"), "OK")
        self.assertEqual(self.fw.motor_until, 0)

    def test_oled(self):
        self.assertEqual(self.fw.feed(b"OLEDPAGE 3 *128\n" + bytes([0xAA]) * 128), b"OK\r\n")
        self.assertEqual(self.fw.frame[3 * 128:4 * 128], bytes([0xAA]) * 128)
        self.assertEqual(x(self.fw, "OLEDPAGE 8 *128"), "ERR 2 bad arg")
        self.assertEqual(x(self.fw, "OLEDPAGE 0 *100"), "ERR 2 bad arg")
        self.assertEqual(self.fw.feed(b"OLEDFRAME *1024\n" + bytes(range(256)) * 4), b"OK\r\n")
        self.assertEqual(self.fw.frame, bytes(range(256)) * 4)
        self.assertEqual(x(self.fw, "OLEDFRAME *10"), "ERR 2 need *1024")
        self.assertEqual(x(self.fw, "OLEDCLR"), "OK")
        self.assertEqual(self.fw.frame, bytes(1024))
        self.assertEqual(x(self.fw, "OLEDCON 300"), "ERR 2 bad arg")
        self.assertEqual(x(self.fw, "OLEDCON 200"), "OK")
        self.assertEqual(self.fw.oled_contrast, 200)
        self.assertEqual(x(self.fw, "OLEDOFF"), "OK")
        self.assertFalse(self.fw.oled_on)
        self.assertEqual(x(self.fw, "OLEDINV 1"), "OK")
        self.assertTrue(self.fw.oled_inverted)

    def test_adc_i2c(self):
        self.assertEqual(x(self.fw, "ADC 5"), "ERR 2 bad channel")
        self.assertEqual(x(self.fw, "ADC 63"), "OK 320")
        self.assertEqual(x(self.fw, "I2CTR 6B 00 1"), "ERR 2 bad addr")   # 地址是十进制（固件的数值参数都是）
        self.assertEqual(x(self.fw, "I2CTR 107 00 1"), "OK 05")           # QMI8658 (0x6B) WHO_AM_I
        self.assertEqual(x(self.fw, "I2CTR 32 00 1"), "ERR 3 i2c st=2")   # 没有这个器件
        self.assertEqual(x(self.fw, "I2CTR 73 02 0 01 60"), "OK")          # TCN75 设成 12 位
        self.assertEqual(x(self.fw, "I2CTR 73 00 2"), "OK 1780")          # 23.5°C
        r = x(self.fw, "I2CTR 68 00 6")
        self.assertEqual(r[:3], "OK ")
        raw = bytes.fromhex(r[3:])
        self.assertEqual(len(raw), 6)
        self.assertEqual(crc8(raw[0:2]), raw[2])                          # SHT40 的 CRC
        self.assertEqual(crc8(raw[3:5]), raw[5])
        self.assertEqual(x(self.fw, "I2CTR 107 00 33"), "ERR 2 bad rlen")
        self.assertEqual(x(self.fw, "I2CTR 107 01 1 ZZ"), "ERR 2 bad data")
        self.assertEqual(x(self.fw, "I2CTR 107 01 1"), "ERR 2 bad data")   # 少一个数据字节
        self.assertEqual(x(self.fw, "I2CTR 107 01 0 ff"), "OK")            # 数据字节是十六进制，大小写都行
        self.assertEqual(x(self.fw, "I2CSCAN"), "OK 10,38,3C,44,49,50,57,6B,6F")

    def test_eeprom(self):
        x(self.fw, "I2CTR 80 03 0 10 00 A5")                               # 24C128 (0x50)：两字节地址
        self.assertEqual(self.fw.eeprom50[0x1000], 0xA5)
        self.assertEqual(x(self.fw, "I2CTR 80 02 1 10 00"), "OK A5")
        x(self.fw, "I2CTR 87 02 0 20 5A")                                   # MCP79410 的 EEPROM (0x57)：一字节地址
        self.assertEqual(x(self.fw, "I2CTR 87 01 1 20"), "OK 5A")

    def test_rstinfo_and_reset(self):
        r = x(self.fw, "RSTINFO")
        self.assertEqual(r, "OK boots=1 pcon=3F cause=POR  prev=none")
        self.clk.advance(3.2)
        self.assertEqual(x(self.fw, "RESET"), "OK")
        self.assertEqual(x(self.fw, "RSTINFO"), "OK boots=2 pcon=3F cause=RESET-INST  prev=up:3200 pcon:3F req:1")
        self.assertEqual(self.fw.uptime_ms(), 0)
        self.assertEqual(self.fw.baud, 115200)

    def test_payload_timeout(self):
        self.assertEqual(self.fw.feed(b"SRAMW 0 *5\nab"), b"")             # 没收满不回话
        self.clk.advance(0.4)
        self.assertEqual(self.fw.feed(b""), b"")                           # 500ms 内还行
        self.clk.advance(0.2)
        self.assertEqual(self.fw.feed(b""), b"ERR 5 payload timeout\r\n")
        self.assertEqual(x(self.fw, "PING").startswith("OK PONG"), True)   # 之后恢复正常
        self.assertEqual(self.fw.pay_drop, 3)

    def test_line_timeout(self):
        self.assertEqual(self.fw.feed(b"LED"), b"")
        self.clk.advance(2.1)
        self.assertEqual(self.fw.feed(b""), b"ERR 7 line timeout\r\n")
        self.assertEqual(self.fw.feed(b" 5\n"), b"ERR 1 unknown\r\n")    # 残行已被丢弃：剩下的半条成了独立命令

    def test_ir(self):
        self.assertEqual(x(self.fw, "IRREAD"), "OK none drop=0")
        self.fw.ir_send(0x00, 0x45)
        r = x(self.fw, "IRREAD")
        self.assertTrue(r.startswith("OK 00000000/0,"))                    # 第一个边沿之后是低电平（引导码）
        self.assertEqual(len(r.split(" drop=")[0].split(",")), 32)        # 一帧 NEC 有 67 个边沿，缓冲只留 32
        self.assertEqual(r.split("drop=")[1], "35")
        for _ in range(40):                                                # 环形缓冲 32 项，多了要计丢弃
            self.fw._ir_edge(1)
        self.assertEqual(x(self.fw, "IRREAD").split("drop=")[1], "43")    # 上一次读空了缓冲：再放 40 个，丢 8 个
        self.assertEqual(self.fw.ir_send(0, 0, True), None)               # 重复码只有两个边沿
        self.assertEqual(x(self.fw, "IRREAD").split(" drop=")[0].count("/"), 2)
        self.assertEqual(x(self.fw, "IRSTART"), "OK")                      # v3：IRSTART 同时清丢弃数
        self.assertEqual(x(self.fw, "IRREAD"), "OK none drop=0")

    def test_hb(self):
        self.assertEqual(x(self.fw, "HB 100"), "OK")
        self.clk.advance(0.15)
        self.assertTrue(self.fw.feed(b"").startswith(b"HB "))

    def test_misc(self):
        self.assertTrue(x(self.fw, "TMR1").startswith("OK d=2"))
        self.assertTrue(x(self.fw, "RXCOUNT").startswith("OK "))
        self.assertEqual(x(self.fw, "RXLINE"), "OK rb6=1 rb7=1 low_ms=0")
        self.assertEqual(x(self.fw, "PINS"), "OK A=F2 B=D1 C=3B")
        self.fw.press("ok")
        self.assertEqual(x(self.fw, "PINS"), "OK A=F2 B=C1 C=3B")


class TestMelody(unittest.TestCase):
    def setUp(self):
        self.clk, self.fw = make()

    def notes(self, *pairs):
        return b"".join(bytes([h & 0xFF, h >> 8, m & 0xFF, m >> 8]) for h, m in pairs)

    def test_play_sequence(self):
        data = self.notes((1000, 100), (0, 100), (2000, 50))
        self.assertEqual(self.fw.feed(b"MELODY 2 *12\n" + data), b"OK\r\n")
        self.assertEqual(self.fw.sounding(), {2: 1000})
        self.clk.advance(0.12)
        self.assertEqual(self.fw.sounding(), {})                           # 休止
        self.clk.advance(0.1)
        self.assertEqual(self.fw.sounding(), {2: 2000})
        self.assertEqual(x(self.fw, "MELODY"), "OK done=0 pos=3 total=3")
        self.clk.advance(0.06)
        self.assertEqual(self.fw.sounding(), {})
        self.assertEqual(x(self.fw, "MELODY"), "OK done=1 pos=3 total=3")
        self.assertEqual([s[1:3] for s in self.fw.sound_log], [(2, 1000), (2, 2000)])

    def test_tone_interrupts_melody(self):
        self.fw.feed(b"MELODY 1 *8\n" + self.notes((1000, 500), (500, 500)))
        self.assertEqual(x(self.fw, "TONE 1 0"), "OK")
        self.assertIsNone(self.fw.melody)
        self.assertEqual(self.fw.sounding(), {})

    def test_bad_melody(self):
        self.assertEqual(x(self.fw, "MELODY 3 *4"), "ERR 2 bad device")
        self.assertEqual(x(self.fw, "MELODY 1 *5"), "ERR 2 need *4n")
        self.assertEqual(x(self.fw, "MELODY 1 *1028"), "ERR 2 need *4n")
        self.assertEqual(x(self.fw, "MELODY"), "OK done=1 pos=0 total=0")


class TestLoopback(unittest.TestCase):
    def test_roundtrip(self):
        link = LoopbackLink()
        link.open()
        p = Protocol(link, timeout=0.2)
        self.assertEqual(p.command("LED 7"), "")
        self.assertEqual(link.fw.led_value, 7)
        with self.assertRaises(Aimika_bridgeCommandError):
            p.command("FROB")
        self.assertEqual(p.binary("DUMP 10", 10), bytes(range(10)))
        self.assertEqual(p.command("BAUD 460800", retries=0), "")
        self.assertEqual(link.fw.baud, 460800)                             # 链路自己的波特率由 Bridge.set_baud 改


class TestNec(unittest.TestCase):
    def test_pulse_lengths(self):
        ps = nec_pulses(0x00, 0x45)
        self.assertEqual(ps[0], (0, 9000))
        self.assertEqual(ps[1], (1, 4500))
        self.assertEqual(len(ps), 67)
        self.assertEqual(nec_pulses(0, 0, True), [(0, 9000), (1, 2250)])


if __name__ == "__main__":
    unittest.main()
