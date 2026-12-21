"""示例：马达震动

用法：
    python3 examples/motor.py --sim                  # 模拟器，不碰硬件
    python3 examples/motor.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("马达震动").parse_args()
    with connect(args) as b:
        print("马达：震动 300ms")
        b.motor.run(300)
        time.sleep(0.5)
        b.motor.stop()
        print("完成")


if __name__ == "__main__":
    main()
