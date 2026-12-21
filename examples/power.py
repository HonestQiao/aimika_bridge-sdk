"""示例：电源电压与 ADC

用法：
    python3 examples/power.py --sim                  # 模拟器，不碰硬件
    python3 examples/power.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("电源电压与 ADC").parse_args()
    with connect(args) as b:
        b.power.refresh()
        print("电源电压：", [f"{v:.3f} V" for v in b.power.volts()])
        print("电源电压已列出（VBUS1-4）")


if __name__ == "__main__":
    main()
