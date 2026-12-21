"""examples 公共助手：统一的连接参数与打印。

每个示例都支持 --port 指定串口、--sim 用模拟器（不碰硬件）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from aimika_bridge import Aimika_bridge  # noqa: E402


def parser(title: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=title)
    p.add_argument("--port", help="串口，如 /dev/cu.usbmodem142101；不填则自动发现")
    p.add_argument("--sim", action="store_true", help="用模拟器运行（不碰硬件、不发声）")
    return p


def connect(args) -> Aimika_bridge:
    return Aimika_bridge(args.port, simulate=args.sim).connect()
