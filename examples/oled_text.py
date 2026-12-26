"""示例：OLED 文字显示

用法：
    python3 examples/oled_text.py --sim                  # 模拟器，不碰硬件
    python3 examples/oled_text.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("OLED 文字显示").parse_args()
    with connect(args) as b:
        b.oled.clear().text("AIMIKA_BRIDGE", 0, 0, 16).text("FW 1.1.0", 0, 20, 16).show()
        time.sleep(2.0)
        b.oled.clear().text("Hello, World!", 0, 24, 16).show()
        time.sleep(1.0)
        print("OLED 文字已显示")


if __name__ == "__main__":
    main()
