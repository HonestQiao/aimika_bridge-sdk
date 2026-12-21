"""示例：EEPROM 读写

用法：
    python3 examples/eeprom.py --sim                  # 模拟器，不碰硬件
    python3 examples/eeprom.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("EEPROM 读写").parse_args()
    with connect(args) as b:
        data = b"aimika_bridge"
        b.eeprom.write(0x0000, data)
        back = b.eeprom.read(0x0000, len(data))
        print("写入：", data)
        print("读回：", back)
        print("一致：", back == data)


if __name__ == "__main__":
    main()
