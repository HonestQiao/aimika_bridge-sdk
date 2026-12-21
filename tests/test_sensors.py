import datetime as dt
import os
import unittest

import helpers  # noqa: F401
from aimika_bridge import Aimika_bridge


class TestSensorsSim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Aimika_bridge(simulate=True).connect()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()

    def test_sht40(self):
        self.assertEqual(self.b.sht40.read(), (23.5, 45.0))
        self.assertEqual(self.b.temperature(), 23.5)
        self.assertEqual(self.b.humidity(), 45.0)
        self.b.sht40.reset()

    def test_tcn75(self):
        self.assertEqual(self.b.tcn75.read(), 23.5)
        self.b.sim.env["tcn75_c"] = -10.25
        self.assertEqual(self.b.tcn75.read(), -10.25)

    def test_light(self):
        li = self.b.light
        r = li.read()                                   # 第一次读会自动 setup
        self.assertEqual((r["data0"], r["data1"], r["prox"]), (120, 30, 12))
        li.setup(25)                                    # 红外 LED 25mA
        self.assertEqual(self.b.board.i2c_xfer(0x38, b"\x42", 1), b"\x02")
        li.close()
        self.assertFalse(li._on)

    def test_imu(self):
        imu = self.b.imu
        r = imu.read()
        self.assertEqual(r["accel"], {"x": 0.0, "y": 0.0, "z": 1.0})      # 静止：z 轴 1g
        self.assertEqual(r["gyro"], {"x": 0.0, "y": 0.0, "z": 0.0})
        self.assertEqual(imu.temperature(), 30.0)
        self.b.sim.env["gyro"] = (128, 256, -128)                          # 零偏：1 / 2 / −1 dps
        self.assertAlmostEqual(imu.read()["gyro"]["x"], 1.0)
        self.assertEqual(imu.calibrate(10), (1.0, 2.0, -1.0))
        g = imu.read()["gyro"]
        self.assertTrue(all(abs(v) < 1e-9 for v in g.values()), g)         # 减掉零偏后是 0

    def test_power(self):
        p = self.b.power
        self.assertEqual(p.volts(), [4.8149, 4.8198, 0.1338, 0.0869])
        self.assertEqual(p.sense_volts(), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(p.id(), {"product": 0x7B, "vendor": 0x54, "version": 2})

    def test_rtc(self):
        self.assertEqual(self.b.rtc.now(), dt.datetime(2026, 2, 13, 10, 0, 0))   # 板上那块从没对过时间
        t = dt.datetime(2026, 12, 20, 16, 30, 5)                                 # 周日
        self.b.rtc.set(t)
        self.assertEqual(self.b.rtc.now(), t)
        self.b.rtc.set()                                                          # 不给：用电脑时间
        self.assertLess(abs((self.b.rtc.now() - dt.datetime.now()).total_seconds()), 5)

    def test_eeprom(self):
        ee = self.b.eeprom
        data = os.urandom(100)
        ee.write(60, data)                                # 跨过 64 字节的页边界
        self.assertEqual(ee.read(60, 100), data)
        self.assertEqual(ee.read(0, 4), bytes(4))
        with self.assertRaises(ValueError):
            ee.write(16 * 1024 - 2, b"abcd")

    def test_adc(self):
        adc = self.b.adc
        self.assertEqual(adc.read(63), 320)
        self.assertAlmostEqual(adc.vdd(), 3.2768)
        self.assertAlmostEqual(adc.volts(0), 512 * 3.2768 / 1024)

    def test_read_all(self):
        r = self.b.sensors(imu_samples=3)
        self.assertEqual(set(r), {"sht40", "tcn75", "imu", "power", "rtc", "adc"})
        self.assertEqual(r["sht40"]["temp_c"], 23.5)
        self.assertEqual(r["imu"]["accel"]["z"], 1.0)
        self.assertEqual(len(r["power"]["vbus"]), 4)


if __name__ == "__main__":
    unittest.main()
