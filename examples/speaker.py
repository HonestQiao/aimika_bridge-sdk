"""示例：扬声器与内置曲目

用法：
    python3 examples/speaker.py --sim                  # 模拟器，不碰硬件
    python3 examples/speaker.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("扬声器与内置曲目").parse_args()
    with connect(args) as b:
        print("扬声器：音阶 + 内置曲目")
        for hz in (523, 587, 659, 698, 784):
            b.speaker.tone(hz, 150)
            time.sleep(0.18)
        print("播放《小星星》")
        b.speaker.play("小星星", wait=True)
        print("完成")


if __name__ == "__main__":
    main()
