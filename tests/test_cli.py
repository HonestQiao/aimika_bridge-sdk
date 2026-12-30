import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401
from aimika_bridge import __version__
from aimika_bridge.cli import EXIT_ERROR, EXIT_OK, main


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(list(args))
    return code, out.getvalue()


def run_json(*args):
    code, text = run(*args)
    return code, json.loads(text)


class TestCliSim(unittest.TestCase):
    def test_doctor(self):
        code, d = run_json("--sim", "doctor", "--json", "-n", "5")
        self.assertEqual(code, EXIT_OK)
        self.assertTrue(d["ok"] and d["healthy"] and d["sim"])
        self.assertEqual(d["proto"], 1)
        self.assertTrue(all(s["ok"] for s in d["steps"]), d["steps"])
        self.assertEqual(len(d["devices"]), 9)
        code, text = run("--sim", "doctor", "-n", "3")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("[OK]", text)
        self.assertIn("一切正常", text)

    def test_info_has_raw_values(self):
        code, d = run_json("--sim", "info", "--json")
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(d["fw"], __version__)
        self.assertEqual(d["boot"], "direct")
        self.assertEqual(d["devices"][0], 0x10)
        self.assertIsInstance(d["uptime_ms"], int)
        self.assertEqual(d["reset"]["boots"], 1)
        self.assertTrue(d["sim"])

    def test_global_options_anywhere(self):
        # 曾出过事：写在子命令后面的默认值把前面的 --sim 盖掉，结果连到了真板子
        for argv in (["--sim", "info", "--json"], ["info", "--sim", "--json"], ["--json", "--sim", "info"]):
            code, d = run_json(*argv)
            self.assertEqual(code, EXIT_OK, argv)
            self.assertTrue(d["sim"], argv)
            self.assertEqual(d["port"], None, argv)

    def test_ping(self):
        code, d = run_json("--sim", "ping", "-n", "3", "--json")
        self.assertEqual((code, d["ping_ms"]["n"]), (EXIT_OK, 3))

    def test_led(self):
        for argv, key in ((["--sim", "led", "50", "--json"], "led"), (["--sim", "led", "on", "--json"], "led"),
                          (["--sim", "led", "blink", "300", "--json"], "led")):
            code, d = run_json(*argv)
            self.assertEqual(code, EXIT_OK, argv)
            self.assertIn(d[key], ("50", "on", "blink"))
        self.assertEqual(run("--sim", "led", "what", "--json")[0], EXIT_ERROR)
        self.assertEqual(run("--sim", "led", "--json")[0], EXIT_ERROR)

    def test_oled_text_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "snap.png")
            code, r = run_json("--sim", "oled", "text", "你好 米卡", "--size", "20", "--json", "--snapshot", p)
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(r["oled"], "text")
            self.assertTrue(os.path.exists(p))
            self.assertGreater(os.path.getsize(p), 0)
        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                code, r = run_json("--sim", "oled", "text", "Hi", "--json")   # 模拟模式默认存 aimika_bridge_oled.png
            finally:
                os.chdir(cwd)
            self.assertEqual(code, EXIT_OK)
            self.assertTrue(os.path.exists(os.path.join(d, "aimika_bridge_oled.png")))
            self.assertEqual(os.path.realpath(r["snapshot"]), os.path.realpath(os.path.join(d, "aimika_bridge_oled.png")))

    def test_oled_others(self):
        self.assertEqual(run_json("--sim", "oled", "clear", "--json")[0], EXIT_OK)
        self.assertEqual(run_json("--sim", "oled", "fill", "--json")[0], EXIT_OK)
        self.assertEqual(run_json("--sim", "oled", "contrast", "200", "--json")[0], EXIT_OK)
        self.assertEqual(run_json("--sim", "oled", "invert", "--json")[0], EXIT_OK)
        self.assertEqual(run_json("--sim", "oled", "off", "--json")[0], EXIT_OK)
        self.assertEqual(run("--sim", "oled", "nonsense", "--json")[0], EXIT_ERROR)
        self.assertEqual(run("--sim", "oled", "--json")[0], EXIT_ERROR)              # 没说干什么：打印用法
        self.assertEqual(run("--sim", "oled", "text", "--json")[0], EXIT_ERROR)      # 没给文字

    def test_oled_image(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src.png")
            Image.new("L", (200, 100), 128).save(src)
            code, r = run_json("--sim", "oled", "image", src, "--json", "--snapshot", os.path.join(d, "s.png"))
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(r["oled"], "image")

    def test_sound(self):
        code, d = run_json("--sim", "beep", "--json", "--wait")
        self.assertEqual((code, d["dev"], d["hz"], d["ms"]), (EXIT_OK, "speaker", 2000, 200))
        code, d = run_json("--sim", "beep", "1500", "50", "--dev", "buzzer", "--json")
        self.assertEqual((d["dev"], d["hz"], d["ms"]), ("buzzer", 1500, 50))
        code, d = run_json("--sim", "play", "t:d=8,o=5,b=400:c,d,e", "--json", "--wait")
        self.assertEqual(code, EXIT_OK)
        self.assertAlmostEqual(d["seconds"], 0.225, delta=0.006)      # 400 bpm 的三个八分音符
        self.assertEqual(run_json("--sim", "play", "没有这首歌", "--json")[0], EXIT_ERROR)
        code, d = run_json("--sim", "motor", "300", "--json")
        self.assertEqual((code, d["ms"]), (EXIT_OK, 300))
        self.assertEqual(run_json("--sim", "motor", "5000", "--json")[0], EXIT_ERROR)

    def test_keys(self):
        code, d = run_json("--sim", "keys", "--json")
        self.assertEqual(d["pressed"], [])
        code, d = run_json("--sim", "keys", "wait", "--timeout", "0.1", "--json")
        self.assertEqual((code, d["pressed"], d["key"]), (EXIT_OK, False, "超时，没有按键"))

    def test_ir_and_songs_and_raw(self):
        code, d = run_json("--sim", "ir", "--timeout", "0.1", "--json")
        self.assertEqual((code, d["frames"]), (EXIT_OK, []))
        code, d = run_json("--sim", "songs", "--json")
        self.assertEqual(sorted(d["songs"]), sorted(["小星星", "两只老虎", "欢乐颂", "生日歌"]))
        code, d = run_json("--sim", "raw", "HELLO", "--json")
        self.assertTrue(d["response"].startswith(f"OK AIMIKA_BRIDGE fw={__version__}"))
        code, d = run_json("--sim", "raw", "LED", "5000", "--json")
        self.assertEqual((code, d["ok"]), (EXIT_ERROR, False))
        self.assertIn("ERR 2", d["error"])

    def test_no_command(self):
        code, text = run()
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("usage", text)


class TestPackagedFirmware(unittest.TestCase):
    """固件信息：SDK 不随包附带 hex，hex_info 读取指定目录（如固件仓库的 firmware/）。"""

    def test_hex_info(self):
        import hashlib
        import os
        from aimika_bridge import firmware
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(firmware.hex_info(d))                         # 目录里没有 hex
            data = b":020000040000FA\n:00000001FF\n"
            with open(os.path.join(d, firmware.HEX_NAME), "wb") as f:
                f.write(data)
            info = firmware.hex_info(d)
            self.assertEqual(info["md5"], hashlib.md5(data).hexdigest())
            self.assertEqual((info["fw"], info["proto"]), (None, None))     # 有 hex、没有版本文件
            with open(os.path.join(d, firmware.VERSION_NAME), "w") as f:
                f.write("0.3.0 1\n")
            info = firmware.hex_info(d)
            self.assertEqual((info["fw"], info["proto"], info["bytes"]), ("0.3.0", 1, len(data)))

    def test_hints(self):
        from aimika_bridge.firmware import flash_hint
        self.assertIn("不随包附带", flash_hint(None))
        self.assertIn("aimika_bridge_v1.2.0.hex", flash_hint(None))
        self.assertIn("aimika_bridge_v1.2.0_app.hex", flash_hint(None))
        self.assertIn("aimika_bridge_v1.2.0.hex", flash_hint({"path": "/x/aimika_bridge_v1.2.0.hex", "md5": "ab" * 16, "fw": "0.3.0", "proto": 1}))
        self.assertNotIn("协议", flash_hint({"path": "/x/aimika_bridge_v1.2.0.hex", "md5": "ab" * 16, "fw": None, "proto": None}))


if __name__ == "__main__":
    unittest.main()
