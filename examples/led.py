"""示例：LED 亮度与闪烁

用法：
    python3 examples/led.py --sim                  # 模拟器，不碰硬件
    python3 examples/led.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("LED 亮度与闪烁").parse_args()
    with connect(args) as b:
        print("LED：亮 → 半亮 → 灭 → 闪烁")
        b.led.on();    time.sleep(0.4)
        b.led.level(0.5); time.sleep(0.4)
        b.led.off();   time.sleep(0.4)
        b.led.blink(500); time.sleep(2.0)
        b.led.off()
        print("完成")


if __name__ == "__main__":
    main()
