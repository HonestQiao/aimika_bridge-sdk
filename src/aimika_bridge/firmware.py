"""随包的固件文件 ``firmware/aimika_bridge_v1.1.0.hex``——用 MPLAB SNAP（或 IPE）烧进板子。

包里没带固件时 :func:`hex_info` 返回 ``None``（源码目录直接跑的时候就是这样）。
"""

from __future__ import annotations

import hashlib
import os

FIRMWARE_DIR = os.path.join(os.path.dirname(__file__), "firmware")
HEX_NAME = "aimika_bridge_v1.1.0.hex"
VERSION_NAME = "aimika_bridge.version"       # 两项：固件版本、协议版本，比如 "1.1.0 1"


def hex_info(directory: str = FIRMWARE_DIR) -> dict | None:
    """随包固件的信息：路径、字节数、md5、固件版本、协议版本。没带固件返回 None。"""
    hex_path = os.path.join(directory, HEX_NAME)
    if not os.path.isfile(hex_path):
        return None
    with open(hex_path, "rb") as f:
        data = f.read()
    info: dict = {"path": hex_path, "bytes": len(data), "md5": hashlib.md5(data).hexdigest(),
                  "fw": None, "proto": None}
    try:
        with open(os.path.join(directory, VERSION_NAME), encoding="ascii") as f:
            fw, proto = f.read().split()
        info["fw"], info["proto"] = fw, int(proto)
    except (OSError, ValueError):
        pass
    return info


def flash_hint(info: dict | None) -> str:
    """给 ``aimika_bridge doctor`` 用的一句话。"""
    if info is None:
        return ("这个包没有带固件文件；到 https://github.com/HonestQiao/aimika_bridge-firmware "
                "找 aimika_bridge_v1.1.0.hex，或看文档 https://github.com/HonestQiao/aimika_bridge-docs")
    ver = f"v{info['fw']}、协议 {info['proto']}、" if info["fw"] else ""
    return (f"随包固件：{info['path']}（{ver}md5 {info['md5']}）。"
            "烧录：MPLAB IPE 选 PIC18F27Q10、导入这个 hex、Program；或用固件仓库根目录的 flash.sh"
            "（文档：https://github.com/HonestQiao/aimika_bridge-docs）")
