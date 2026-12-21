"""示例：IMU 加速度与陀螺

用法：
    python3 examples/imu.py --sim                  # 模拟器，不碰硬件
    python3 examples/imu.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("IMU 加速度与陀螺").parse_args()
    with connect(args) as b:
        print("IMU 静置读数：")
        d = b.imu.read()
        for k, v in d.items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
