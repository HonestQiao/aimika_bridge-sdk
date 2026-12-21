"""示例：按键读取与等待

用法：
    python3 examples/buttons.py --sim                  # 模拟器，不碰硬件
    python3 examples/buttons.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("按键读取与等待").parse_args()
    with connect(args) as b:
        print("当前按键状态：", b.buttons.state())
        print("按下任意键（5 秒内）...")
        key = b.buttons.wait(timeout=5.0)
        print("按下的键：", key)
        print("最近事件：", b.buttons.events())


if __name__ == "__main__":
    main()
