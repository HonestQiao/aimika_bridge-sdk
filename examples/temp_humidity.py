"""示例：温湿度 SHT40

用法：
    python3 examples/temp_humidity.py --sim                  # 模拟器，不碰硬件
    python3 examples/temp_humidity.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("温湿度 SHT40").parse_args()
    with connect(args) as b:
        print(f"温度：{b.temperature():.2f} °C")
        print(f"湿度：{b.humidity():.1f} %RH")


if __name__ == "__main__":
    main()
