"""示例：OLED 图形绘制

用法：
    python3 examples/oled_graphics.py --sim                  # 模拟器，不碰硬件
    python3 examples/oled_graphics.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("OLED 图形绘制").parse_args()
    with connect(args) as b:
        b.oled.clear()
        b.oled.rect(2, 2, 30, 20, fill=None).rect(32, 2, 60, 20, fill=1)
        b.oled.line([(2, 30), (30, 50), (60, 30), (90, 50), (126, 30)])
        for x in range(0, 128, 8):
            b.oled.pixel(x, 60, 1)
        b.oled.show()
        time.sleep(3.0)
        print("OLED 图形已显示")


if __name__ == "__main__":
    main()
