"""验证 MCP 服务器：以 MCP 客户端身份拉起 aimika_bridge-mcp，列工具并逐个调用。

默认用模拟器模式（AIMIKA_BRIDGE_SIM=1），不占串口、不发声，可随时运行。
用法：
    .venv/bin/python tools/verify_mcp.py            # 模拟器
    .venv/bin/python tools/verify_mcp.py --real     # 连真板（占串口）
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SDK = Path(__file__).resolve().parent.parent


async def main(real: bool = False) -> int:
    env = os.environ.copy()
    if not real:
        env["AIMIKA_BRIDGE_SIM"] = "1"
    params = StdioServerParameters(
        command=str(SDK / ".venv" / "bin" / "aimika_bridge-mcp"),
        args=[],
        env=env,
        cwd=str(SDK),
    )
    mode = "真板" if real else "模拟器"
    print(f"=== MCP 客户端验证（{mode}模式）===")
    failures = 0
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            si = init.server_info
            print(f"服务器: {si.name} v{si.version}")

            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print(f"\n工具列表（{len(names)} 个）:")
            for t in tools.tools:
                print(f"  - {t.name}: {(t.description or '')[:60]}")
            if not names:
                print("  [失败] 没有工具"); return 1

            # 逐个调用（只读/显示类，不发声不震动）
            calls = [
                ("board_info", {}),
                ("temperature_humidity", {}),
                ("read_sensors", {}),
                ("show_temperature_humidity", {}),
                ("oled_text", {"text": "MCP OK", "size": 16}),
                ("oled_clear", {}),
                ("set_led", {"brightness": 900}),
                ("list_songs", {}),
                ("read_buttons", {}),
                ("stop_all", {}),
            ]
            print("\n逐项调用:")
            for name, args in calls:
                try:
                    r = await session.call_tool(name, args)
                    text = "".join(getattr(c, "text", "") for c in r.content)
                    is_err = getattr(r, "isError", False)
                    flag = "失败" if is_err else "OK"
                    if is_err:
                        failures += 1
                    print(f"  [{flag}] {name}({args}) -> {text[:100]}")
                except Exception as exc:
                    failures += 1
                    print(f"  [失败] {name} 抛异常: {type(exc).__name__}: {exc}")

    print(f"\n结果: {len(calls) - failures}/{len(calls)} 通过")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    real = "--real" in sys.argv
    sys.exit(asyncio.run(main(real)))
