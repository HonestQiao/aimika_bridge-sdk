"""示例：红外遥控接收

用法：
    python3 examples/ir.py --sim                  # 模拟器，不碰硬件
    python3 examples/ir.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("红外遥控接收").parse_args()
    with connect(args) as b:
        print("等待红外按键（5 秒）...")
        frame = b.ir.wait(timeout=5.0)
        print("收到：", frame)
        print("最近帧：", b.ir.capture(seconds=1.0))


if __name__ == "__main__":
    main()
