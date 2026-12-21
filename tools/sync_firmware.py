#!/usr/bin/env python3
"""把编译好的固件放进 SDK 包里（`src/aimika_bridge/firmware/`），顺带记下版本号。

  python3 tools/sync_firmware.py                 # 用 aimika_bridge/firmware/firmware/aimika_bridge_v1.0.0.hex
  python3 tools/sync_firmware.py 别的.hex         # 用指定的 hex

固件版本、协议版本从 https://github.com/HonestQiao/aimika_bridge-firmware 的 src/board.h 中 FW_VERSION / PROTO_VERSION 读。
带诊断命令的构建（AIMIKA_BRIDGE_DIAG 不是 0）默认拒绝打包，确认要打包就加 --allow-diag。
"""

import argparse
import hashlib
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC_DIR = os.path.join(ROOT, "firmware")
DST_DIR = os.path.join(ROOT, "sdk", "src", "aimika_bridge", "firmware")


def define(text: str, name: str) -> str:
    m = re.search(rf'^#define\s+{name}\s+(.+?)\s*(?:/\*.*)?$', text, re.M)
    if not m:
        sys.exit(f"board.h 里找不到 #define {name}")
    return m.group(1).strip().strip('"')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("hex", nargs="?", default=os.path.join(SRC_DIR, "firmware", "aimika_bridge_v1.0.0.hex"))
    ap.add_argument("--allow-diag", action="store_true", help="允许打包带诊断命令的构建")
    a = ap.parse_args()
    with open(os.path.join(SRC_DIR, "src", "board.h"), encoding="utf-8") as f:
        src = f.read()
    fw, proto, diag = define(src, "FW_VERSION"), define(src, "PROTO_VERSION"), define(src, "AIMIKA_BRIDGE_DIAG")
    if diag != "0" and not a.allow_diag:
        sys.exit(f"board.h 里 AIMIKA_BRIDGE_DIAG={diag}：带诊断命令（RD/WR/WDTTEST…）的构建不进发布包。"
                 "发布版改成 0 重新编译；只是自己调试要打包就加 --allow-diag")
    with open(a.hex, "rb") as f:
        data = f.read()
    if not data.lstrip().startswith(b":"):                          # Intel HEX 每条记录都以冒号开头
        sys.exit(f"{a.hex} 不像 Intel HEX 文件")
    if not re.search(rb"^:00000001FF\r?$", data, re.M):
        sys.exit(f"{a.hex} 没有结束记录（:00000001FF），文件不完整")
    os.makedirs(DST_DIR, exist_ok=True)
    shutil.copyfile(a.hex, os.path.join(DST_DIR, "aimika_bridge_v1.0.0.hex"))
    with open(os.path.join(DST_DIR, "aimika_bridge.version"), "w", encoding="ascii") as f:
        f.write(f"{fw} {proto}\n")
    md5 = hashlib.md5(data).hexdigest()
    print(f"已打包 aimika_bridge v{fw}（协议 {proto}{'，带诊断命令' if diag != '0' else ''}）")
    print(f"  {len(data)} 字节  md5 {md5}")
    print(f"  → {DST_DIR}/aimika_bridge_v1.0.0.hex")
    return 0


if __name__ == "__main__":
    sys.exit(main())
