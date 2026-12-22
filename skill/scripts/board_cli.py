#!/usr/bin/env python3
"""无 MCP 服务器时的统一板子操作入口，与 38 个 MCP 工具一一对应。

直接复用 aimika_bridge.mcp_server 的工具函数（import 不会启动 stdio 服务、
也不会连接串口），因此能力、参数与返回 JSON 与 MCP 完全一致，不重复实现协议。
每次调用为短连接，执行完即关闭串口，不与常驻 MCP 进程抢口。

用法：
    python scripts/board_cli.py --probe                          # 探测 MCP 与串口状态
    python scripts/board_cli.py show_env_panel                   # 核心中文面板
    python scripts/board_cli.py oled_text --args '{"text":"你好"}'
    python scripts/board_cli.py --sim board_info                 # 模拟器模式
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import serial

from aimika_bridge import mcp_server
from aimika_bridge.client import Aimika_bridge


def tool_names() -> list[str]:
    return sorted(mcp_server.server._tool_manager._tools)


def mcp_process_running() -> bool | None:
    """检查本机是否有 aimika_bridge-mcp 进程；不可查询时返回 None。

    注意：进程存在不等于已占用串口，串口是否独占以 probe_port 为准。
    """
    try:
        if sys.platform == "win32":
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | Select-Object -ExpandProperty CommandLine"],
                text=True, stderr=subprocess.DEVNULL, timeout=5,
            )
        else:
            out = subprocess.check_output(["ps", "-eo", "args"], text=True,
                                          stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        return None
    return any("aimika_bridge-mcp" in line and "board_cli" not in line
               for line in out.splitlines())


def mcp_configured() -> bool:
    cfg = Path.home() / ".workbuddy" / "mcp.json"
    try:
        return "aimika_bridge" in json.loads(cfg.read_text(encoding="utf-8")).get("mcpServers", {})
    except Exception:
        return False


def probe_port() -> tuple[str | None, bool]:
    """以独占方式试开目标串口：能打开即空闲，否则已被占用。不读写任何数据。

    必须与 SDK transport.SerialLink.open 的 exclusive=True 一致，
    否则 macOS 上不带 flock 的试开会误判为「空闲」。
    """
    cands = [p for p in Aimika_bridge.ports() if p.is_aimika_bridge]
    if not cands:
        cands = Aimika_bridge.ports()
    if not cands:
        return None, False
    port = cands[0].device
    try:
        with serial.Serial(port, timeout=0.1, exclusive=True):
            pass
        return port, True
    except Exception:
        return port, False


def do_probe() -> str:
    port, free = probe_port()
    running = mcp_process_running()
    configured = mcp_configured()
    if running:
        action = "mcp"
        note = "MCP 进程在运行；优先用 MCP 工具，勿启动 CLI 以免抢串口。"
    elif not free:
        action = "mcp_or_busy"
        note = (f"串口 {port} 已被独占（常驻 MCP 或其他程序）；"
                "优先调 MCP 工具，若 MCP 不可用请先关闭占口程序，不要启动 CLI。")
    else:
        action = "cli"
        note = f"MCP 未运行且串口 {port} 空闲；可安全走 CLI 短连接。"
    return json.dumps({
        "mcp_configured": configured,
        "mcp_process": running,
        "port": port,
        "port_free": free,
        "recommendation": action,
        "note": note,
    }, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="无 MCP 时的 AI 米卡统一操作入口")
    p.add_argument("tool", nargs="?", help="工具名，与 18 篇的 38 个 MCP 工具同名")
    p.add_argument("--args", default="{}", help="工具入参，JSON 对象")
    p.add_argument("--sim", action="store_true", help="模拟器模式，不碰硬件")
    p.add_argument("--probe", action="store_true", help="只探测 MCP 与串口状态，不操作板子")
    p.add_argument("--list", action="store_true", help="列出全部可用工具名")
    a = p.parse_args(argv)

    if a.list:
        print(json.dumps(tool_names(), ensure_ascii=False))
        return 0
    if a.probe:
        print(do_probe())
        return 0
    if not a.tool:
        p.error("需要指定工具名，或使用 --probe / --list")

    names = tool_names()
    if a.tool not in names:
        print(f"未知工具：{a.tool}（可用：{', '.join(names)}）", file=sys.stderr)
        return 2
    try:
        kwargs = json.loads(a.args)
        if not isinstance(kwargs, dict):
            raise ValueError("--args 必须是 JSON 对象")
    except Exception as exc:
        print(f"--args 解析失败：{exc}", file=sys.stderr)
        return 2

    if a.sim:
        os.environ["AIMIKA_BRIDGE_SIM"] = "1"
    try:
        print(getattr(mcp_server, a.tool)(**kwargs))
        return 0
    finally:
        board = mcp_server._board
        if board is not None:
            try:
                board.close()
            except Exception:
                pass
            mcp_server._board = None


if __name__ == "__main__":
    sys.exit(main())
