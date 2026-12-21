"""示例：蜂鸣器发声

用法：
    python3 examples/buzzer.py --sim                  # 模拟器，不碰硬件
    python3 examples/buzzer.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("蜂鸣器发声").parse_args()
    with connect(args) as b:
        print("蜂鸣器：单音 + 三声提示")
        for hz in (523, 659, 784):
            b.buzzer.tone(hz, 200)
            time.sleep(0.25)
        b.buzzer.beep()
        print("完成")


if __name__ == "__main__":
    main()
