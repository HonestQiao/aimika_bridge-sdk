#!/usr/bin/env python3
"""旋转编码器实时采样：按住测试期间转动编码器，脚本密集读 ENC 并打印每次变化。

用法（J6 模式下，SW2 拨编码器、按住 RA7 开机记住 ENC、USB2TTL 接好）：
    python3 tools/encoder_live_test.py --port /dev/cu.SLAB_USBtoUART

运行后按提示转动编码器旋钮（正反转都可以）；脚本每 50ms 读一次计数，
只在计数变化时打印一行，最后打印汇总。Ctrl+C 可提前结束。
日志同时写入 /tmp/encoder_live.log，便于事后读取分析。
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from aimika_bridge import Aimika_bridge  # noqa: E402

LOG = Path("/tmp/encoder_live.log")
NUM = re.compile(r"-?\d+")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="USB2TTL 串口，如 /dev/cu.SLAB_USBtoUART")
    ap.add_argument("--seconds", type=float, default=30.0, help="采样时长（秒），默认 30")
    args = ap.parse_args()

    log_lines: list[str] = []
    def emit(s: str) -> None:
        print(s, flush=True)
        log_lines.append(s)

    LOG.write_text("", encoding="utf-8")
    b = Aimika_bridge(args.port).connect()
    try:
        # 确认模式与版本
        hello = b.board.command("HELLO")
        if "mode=J6" not in hello:
            emit("!! 当前不是 J6 模式（HELLO 无 mode=J6）。请按住 RA7 开机记住 ENC、SW2 拨编码器后重试（按住 AN2 开机可切回 UART）。")
            return 2
        emit("模式确认：J6（" + hello.strip() + "）")

        # 清零
        r = b.board.command("ENC R")
        m = NUM.search(r)
        emit(f"清零：{r.strip()}（清其中的值={m.group() if m else '?'}）")
        emit("--- 现在开始转动编码器，每 50ms 采样，只在计数变化时打印 ---")

        t0 = time.perf_counter()
        last = 0
        changes = 0
        while (time.perf_counter() - t0) < args.seconds:
            r = b.board.command("ENC")
            m = NUM.search(r)
            if not m:
                emit(f"!! 异常应答：{r.strip()}")
                break
            v = int(m.group())
            if v != last:
                dt = time.perf_counter() - t0
                line = f"[{dt:6.2f}s] ENC {v:+d}"
                emit(line)
                last = v
                changes += 1
            time.sleep(0.05)

        emit(f"--- 结束：{args.seconds:.0f}s 内共 {changes} 次计数变化，最终值 {last:+d} ---")
        return 0 if changes > 0 else 1
    finally:
        b.close()
        LOG.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        emit(f"日志已写入 {LOG}")


if __name__ == "__main__":
    raise SystemExit(main())
