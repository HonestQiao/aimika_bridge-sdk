#!/usr/bin/env python3
"""编码器两相信号诊断：高频读 RXLINE(rb6/rb7电平) 与 ENC，抓取转动时的相序列。

用法（J6 模式）：
    python3 tools/encoder_diag.py --port /dev/cu.SLAB_USBtoUART --seconds 20

运行后按提示缓慢转动编码器；脚本打印 rb6/rb7 电平变化序列（每次变化一行）和计数。
日志写入 /tmp/encoder_diag.log。
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from aimika_bridge import Aimika_bridge  # noqa: E402

LOG = Path("/tmp/encoder_diag.log")
NUM = re.compile(r"-?\d+")


def kv(r: str) -> dict[str, str]:
    return dict(re.findall(r"([a-z0-9]+)=(\S+)", r))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--seconds", type=float, default=20.0)
    args = ap.parse_args()

    out: list[str] = []
    def emit(s: str) -> None:
        print(s, flush=True)
        out.append(s)

    LOG.write_text("", encoding="utf-8")
    b = Aimika_bridge(args.port).connect()
    try:
        hello = b.board.command("HELLO")
        if "mode=J6" not in hello:
            emit("!! 非 J6 模式，请按住 RA7 开机记住 ENC（或按住 AN2 开机切回 UART）")
            return 2
        b.board.command("ENC R")
        emit(f"模式 J6，已清零。空闲电平：{b.board.command('RXLINE').strip()}")
        emit("--- 现在缓慢转动编码器，抓取 rb6/rb7 相序 ---")

        t0 = time.perf_counter()
        last = None
        last_cnt = None
        transitions = 0
        while (time.perf_counter() - t0) < args.seconds:
            r_line = b.board.command("RXLINE")
            d = kv(r_line)
            level = (d.get("rb6", "?"), d.get("rb7", "?"))
            r_enc = b.board.command("ENC")
            m = NUM.search(r_enc)
            cnt = int(m.group()) if m else None
            if level != last or cnt != last_cnt:
                dt = time.perf_counter() - t0
                line = f"[{dt:6.2f}s] rb6={level[0]} rb7={level[1]} ENC={cnt:+d}" if cnt is not None else f"[{dt:6.2f}s] rb6={level[0]} rb7={level[1]}"
                emit(line)
                if level != last:
                    transitions += 1
                last, last_cnt = level, cnt
            # 不 sleep：两条命令本身约 2ms，已经足够密集
        emit(f"--- 结束：{transitions} 次电平变化，最终计数 {last_cnt} ---")
        return 0
    finally:
        b.close()
        LOG.write_text("\n".join(out) + "\n", encoding="utf-8")
        emit(f"日志：{LOG}")


if __name__ == "__main__":
    raise SystemExit(main())
