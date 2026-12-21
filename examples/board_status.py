"""示例：开机状态与串口模式

用法：
    python3 examples/board_status.py --sim                  # 模拟器，不碰硬件
    python3 examples/board_status.py --port /dev/cu.usbmodem142101   # 真板实测
"""
from __future__ import annotations

import time
from _common import parser, connect


def main() -> None:
    args = parser("开机状态与串口模式").parse_args()
    with connect(args) as b:
        hello = b.board.command("HELLO")
        print("HELLO：", hello)
        for cmd in ("MODE", "ENC"):
            try:
                print(f"{cmd}：", b.board.command(cmd))
            except Exception:
                print(f"{cmd}：模拟器不支持")
        print("固件版本：", b.fw_version)


if __name__ == "__main__":
    main()
