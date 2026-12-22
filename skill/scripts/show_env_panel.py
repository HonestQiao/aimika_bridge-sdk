#!/usr/bin/env python3
"""读取温度、湿度、亮度并用中文三行显示到 OLED（Skill 的 CLI 备选路径）。

运行：
    python show_env_panel.py --sim                 # 模拟器，不碰硬件
    python show_env_panel.py                       # 自动发现板子
    python show_env_panel.py --port /dev/cu.xxx    # 指定串口
"""

from __future__ import annotations

import argparse

from aimika_bridge import Aimika_bridge


def main() -> None:
    p = argparse.ArgumentParser(description="读温度、湿度、亮度并中文显示到 OLED")
    p.add_argument("--port", help="串口（默认自动发现）")
    p.add_argument("--sim", action="store_true", help="模拟器模式，不碰硬件")
    args = p.parse_args()

    with Aimika_bridge(args.port, simulate=args.sim) as b:
        t, h = b.sht40.read()
        try:
            light = b.light.read()
            b.oled.clear().text(f"温度 {t:.1f} C", 0, 2, 16) \
                          .text(f"湿度 {h:.0f} %", 0, 22, 16) \
                          .text(f"亮度 {light['data0']}", 0, 42, 16).show()
        finally:
            b.light.close()
        print(f"温度 {t:.1f} C / 湿度 {h:.0f} % / 亮度 {light['data0']}，已中文显示到 OLED")


if __name__ == "__main__":
    main()
