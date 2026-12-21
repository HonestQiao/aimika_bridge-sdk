"""示例：板上时钟 RTC

用法：
    python3 examples/rtc.py --sim                  # 模拟器，不碰硬件
    python3 examples/rtc.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("板上时钟 RTC").parse_args()
    with connect(args) as b:
        print("当前时间：", b.rtc.now())
        print("设置时间：", b.rtc.set())


if __name__ == "__main__":
    main()
