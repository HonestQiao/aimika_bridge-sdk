"""MCP 工具回归测试（模拟器模式，不占串口、不发声、不震动）。"""

from __future__ import annotations

import json
import os
import unittest

try:
    from aimika_bridge import mcp_server
except ImportError:                                   # 没装 [mcp] 可选依赖时跳过
    mcp_server = None


@unittest.skipIf(mcp_server is None, "未安装 mcp 可选依赖")
class McpServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_sim = os.environ.get("AIMIKA_BRIDGE_SIM")
        os.environ["AIMIKA_BRIDGE_SIM"] = "1"
        mcp_server._board = None

    @classmethod
    def tearDownClass(cls):
        if mcp_server._board is not None:
            mcp_server._board.close()
            mcp_server._board = None
        if cls._old_sim is None:
            os.environ.pop("AIMIKA_BRIDGE_SIM", None)
        else:
            os.environ["AIMIKA_BRIDGE_SIM"] = cls._old_sim

    def _call(self, fn, *args, **kwargs) -> dict:
        return json.loads(fn(*args, **kwargs))

    def test_board_info_devices(self):
        r = self._call(mcp_server.board_info)
        self.assertEqual(r["proto"], 1)
        self.assertEqual(r["boot"], "direct")
        self.assertIsInstance(r["devices"], list)
        self.assertEqual(len(r["devices"]), 9)

    def test_doctor_ping_rx(self):
        self.assertTrue(self._call(mcp_server.doctor)["healthy"])
        self.assertEqual(self._call(mcp_server.ping, 3)["n"], 3)
        self.assertIn("total", self._call(mcp_server.rx_counters))

    def test_read_light_closes_light(self):
        r = self._call(mcp_server.read_light)
        self.assertIn("data0", r)
        self.assertFalse(mcp_server._board.light._on)

    def test_show_env_panel_closes_light(self):
        r = self._call(mcp_server.show_env_panel)
        self.assertTrue(r["shown_on_oled"])
        self.assertIn("data0", r["light"])
        self.assertFalse(mcp_server._board.light._on)

    def test_temperature_humidity_single_read(self):
        b = mcp_server._connect()
        calls = []
        orig = b.sht40.read
        b.sht40.read = lambda *a, **kw: (calls.append(1), orig(*a, **kw))[1]
        try:
            r = self._call(mcp_server.temperature_humidity)
            self.assertEqual(len(calls), 1)
            self.assertIn("temp_c", r)
            self.assertIn("humidity", r)
        finally:
            b.sht40.read = orig

    def test_device_validation(self):
        with self.assertRaises(ValueError):
            mcp_server.beep(device="other")
        with self.assertRaises(ValueError):
            mcp_server.play_song("小星星", device="other")
        with self.assertRaises(ValueError):
            mcp_server.led("invalid")

    def test_led_modes(self):
        for mode in ("on", "off", "blink", "level", "raw"):
            self.assertEqual(self._call(mcp_server.led, mode)["mode"], mode)

    def test_oled_ops(self):
        self.assertIn("contrast", self._call(mcp_server.oled_contrast, 100))
        self.assertIn("invert", self._call(mcp_server.oled_invert, False))
        self.assertIn("display", self._call(mcp_server.oled_display, True))
        self.assertTrue(self._call(mcp_server.oled_clear)["cleared"])

    def test_play_song_fields(self):
        r = self._call(mcp_server.play_song, "小星星")
        self.assertEqual(r["song"], "小星星")
        self.assertIn(":d=", r["rtttl"])

    def test_read_ir_frames(self):
        r = self._call(mcp_server.read_ir, 0.01)
        self.assertEqual(r["frames"], [])
        self.assertEqual(r["count"], 0)

    def test_buttons_wait_events(self):
        r = self._call(mcp_server.buttons_wait, "", 0.01)
        self.assertIsNone(r["key"])
        self.assertEqual(self._call(mcp_server.buttons_events)["events"], [])

    def test_rtc_adc_power_imu(self):
        self.assertIn("rtc", self._call(mcp_server.rtc_now))
        self.assertIn("raw", self._call(mcp_server.adc_read, 0))
        self.assertIn("id", self._call(mcp_server.power_detail))
        self.assertEqual(len(self._call(mcp_server.imu_calibrate, 2)["bias"]), 3)

    def test_eeprom_i2c_raw(self):
        self.assertEqual(self._call(mcp_server.eeprom_write, 0x100, "DEADBEEF")["bytes"], 4)
        self.assertEqual(self._call(mcp_server.eeprom_read, 0x100, 4)["data_hex"], "deadbeef")
        self.assertIn("read_hex", self._call(mcp_server.i2c_transfer, 0x6F, "", 1))
        self.assertIn("response", self._call(mcp_server.raw_command, "HELLO"))
        self.assertEqual(len(self._call(mcp_server.i2c_scan)["devices"]), 9)


if __name__ == "__main__":
    unittest.main()
