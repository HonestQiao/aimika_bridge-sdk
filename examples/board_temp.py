"""示例：板温 TCN75 与光照

用法：
    python3 examples/board_temp.py --sim                  # 模拟器，不碰硬件
    python3 examples/board_temp.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("板温 TCN75 与光照").parse_args()
    with connect(args) as b:
        print(f"板温：{b.imu.temperature():.1f} °C")
        try:
            print("光照：", b.board.command("LIGHT"))
        except Exception as e:
            print("光照：模拟器不支持或读取失败（", e, "）")


if __name__ == "__main__":
    main()
