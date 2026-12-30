"""固件信息与烧录提示。

SDK 不随包附带 hex 固件文件：发布版固件统一由固件仓库提供
（https://github.com/HonestQiao/aimika_bridge-firmware ，Gitee 镜像
https://gitee.com/honestqiao/aimika_bridge-firmware）：

    firmware/aimika_bridge_v1.2.0.hex           SNAP 烧录（0x0000 起）
    firmware/aimika_bridge_v1.2.0_app.hex       Type-C 串口烧录（0x0800 起，需先烧引导块）

:func:`hex_info` 支持传入本地目录（例如固件仓库的 ``firmware/`` 目录），
读取 hex 的路径、字节数、md5 与版本；SDK 包内默认没有 hex，返回 ``None``。
"""

from __future__ import annotations

import hashlib
import os

FIRMWARE_DIR = os.path.join(os.path.dirname(__file__), "firmware")
HEX_NAME = "aimika_bridge_v1.2.0.hex"
VERSION_NAME = "aimika_bridge.version"       # 两项：固件版本、协议版本，比如 "1.2.0 1"

FIRMWARE_REPO = "https://github.com/HonestQiao/aimika_bridge-firmware"
DOCS_URL = "https://github.com/HonestQiao/aimika_bridge-docs"


def hex_info(directory: str = FIRMWARE_DIR) -> dict | None:
    """读取指定目录下的固件信息：路径、字节数、md5、固件版本、协议版本。目录里没有 hex 返回 None。"""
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
        app_hex = HEX_NAME.replace(".hex", "_app.hex")
        return (f"SDK 不随包附带固件；到固件仓库 {FIRMWARE_REPO} 获取 {HEX_NAME}（SNAP 烧录）"
                f"或 {app_hex}（Type-C 串口烧录），或看文档 {DOCS_URL}")
    ver = f"v{info['fw']}、协议 {info['proto']}、" if info["fw"] else ""
    return (f"固件：{info['path']}（{ver}md5 {info['md5']}）。"
            "烧录：MPLAB IPE 选 PIC18F27Q10、导入这个 hex、Program；或用固件仓库根目录的 flash.sh"
            f"（文档：{DOCS_URL}）")
