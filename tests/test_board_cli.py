"""Skill 无 MCP 路径回归测试（模拟器模式 + 探针分支，不占串口）。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skill" / "scripts"
sys.path.insert(0, str(SCRIPTS))

try:
    import board_cli
except ImportError:                                   # 没装 [mcp] 可选依赖时跳过
    board_cli = None


@unittest.skipIf(board_cli is None, "未安装 mcp 可选依赖")
class BoardCliTest(unittest.TestCase):
    def test_tool_names_match_mcp(self):
        self.assertEqual(len(board_cli.tool_names()), 38)
        self.assertEqual(set(board_cli.tool_names()),
                         set(board_cli.mcp_server.server._tool_manager._tools))

    def test_probe_recommends_cli_when_port_free(self):
        with patch.object(board_cli, "mcp_process_running", return_value=None), \
             patch.object(board_cli, "probe_port", return_value=("/dev/cu.usbmodem14201", True)):
            r = json.loads(board_cli.do_probe())
        self.assertEqual(r["recommendation"], "cli")
        self.assertTrue(r["port_free"])

    def test_probe_recommends_mcp_when_process_running(self):
        with patch.object(board_cli, "mcp_process_running", return_value=True), \
             patch.object(board_cli, "probe_port", return_value=("/dev/cu.usbmodem14201", False)):
            r = json.loads(board_cli.do_probe())
        self.assertEqual(r["recommendation"], "mcp")
        self.assertFalse(r["port_free"])

    def test_probe_recommends_mcp_or_busy_when_port_locked(self):
        with patch.object(board_cli, "mcp_process_running", return_value=None), \
             patch.object(board_cli, "probe_port", return_value=("/dev/cu.usbmodem14201", False)):
            r = json.loads(board_cli.do_probe())
        self.assertEqual(r["recommendation"], "mcp_or_busy")
        self.assertFalse(r["port_free"])

    def test_show_env_panel_sim(self):
        old = os.environ.get("AIMIKA_BRIDGE_SIM")
        os.environ["AIMIKA_BRIDGE_SIM"] = "1"
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = board_cli.main(["show_env_panel"])
        finally:
            if old is None:
                os.environ.pop("AIMIKA_BRIDGE_SIM", None)
            else:
                os.environ["AIMIKA_BRIDGE_SIM"] = old
            board_cli.mcp_server._board = None
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue().strip())
        self.assertTrue(data["shown_on_oled"])
        self.assertIn("temp_c", data)

    def test_unknown_tool_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(board_cli.main(["nosuchtool"]), 2)


if __name__ == "__main__":
    unittest.main()
