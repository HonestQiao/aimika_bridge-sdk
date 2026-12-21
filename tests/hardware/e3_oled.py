#!/usr/bin/env python3
"""E3：OLED 推帧帧率（固件 v0.2.x，SSD1309 128×64，页寻址）。

三种推法 × 三档波特率：
  FRAME   OLEDFRAME *1024      1024 字节流进 SRAM，固件整屏刷出后回 OK
  PAGE-W  OLEDPAGE p *128 ×8   每页发完等 OK 再发下一页（停等）
  PAGE-P  OLEDPAGE p *128 ×8   八页一口气发完（流水），再收 8 个 OK
渲染在电脑上用 Pillow 完成（中文用系统字体），验证"电脑厚、固件瘦"的架构假设。

用法：python3 e3_oled.py [--port ...] [--message "第一行|第二行|..."] [--contrast 0x40]
"""
import argparse
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, find_port, handshake, open_port  # noqa: E402

BAUDS = (115200, 230400, 460800)
FONT_CANDIDATES = (
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
)


def bits_to_frame(arr):
    """arr: 64 行 × 128 列的 0/1 数组 → 1024 字节（每字节一列 8 个纵向像素，低位在上）"""
    a = np.asarray(arr, dtype=np.uint8).reshape(8, 8, 128)
    weights = (1 << np.arange(8, dtype=np.uint16)).reshape(1, 8, 1)
    return (a * weights).sum(axis=1, dtype=np.uint16).astype(np.uint8).tobytes()


def font(size):
    for p in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render(lines, sizes=None):
    img = Image.new("1", (128, 64), 0)
    d = ImageDraw.Draw(img)
    y = 1
    for i, line in enumerate(lines):
        f = font((sizes or [None] * len(lines))[i] or 16)
        d.text((2, y), line, fill=1, font=f)
        y += (sizes[i] if sizes and sizes[i] else 16) + 3
    return bits_to_frame(np.array(img, dtype=np.uint8))


def moving_block(i):
    img = Image.new("1", (128, 64), 0)
    d = ImageDraw.Draw(img)
    x = (i * 9) % 112
    y = (i * 5) % 48
    d.rectangle([x, y, x + 15, y + 15], fill=1)
    d.text((2, 2), f"{i:02d}", fill=1, font=font(14))
    return bits_to_frame(np.array(img, dtype=np.uint8))


def send_frame(s, data):
    s.reset_input_buffer()
    t0 = time.perf_counter()
    s.write(b"OLEDFRAME *1024\n" + data)
    r = s.readline()
    return (time.perf_counter() - t0) * 1000.0, r.decode(errors="replace").strip()


def send_pages_wait(s, data):
    t0 = time.perf_counter()
    rs = []
    for p in range(8):
        s.write(b"OLEDPAGE %d *128\n" % p + data[p * 128:(p + 1) * 128])
        rs.append(s.readline().decode(errors="replace").strip())
    return (time.perf_counter() - t0) * 1000.0, rs


def send_pages_pipe(s, data):
    s.reset_input_buffer()
    t0 = time.perf_counter()
    for p in range(8):
        s.write(b"OLEDPAGE %d *128\n" % p + data[p * 128:(p + 1) * 128])
    rs = [s.readline().decode(errors="replace").strip() for _ in range(8)]
    return (time.perf_counter() - t0) * 1000.0, rs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--message", default="")
    ap.add_argument("--contrast", default=None, help="留字过夜时把对比度调低，如 0x40")
    ap.add_argument("--frames", type=int, default=30)
    a = ap.parse_args()
    port = a.port or find_port()

    b, s = handshake(port)
    if not s:
        print("板子不回话")
        return 3
    print("HELLO:", cmd(s, "HELLO")[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    t0 = time.perf_counter()
    r = cmd(s, "OLEDINIT", timeout=2.0)[0]
    print(f"OLEDINIT → {r}（{(time.perf_counter() - t0) * 1000:.0f}ms）")
    rc = 0

    solid = bytes([0x00]) * 1024
    checker = bytes([0xAA if (i // 8) % 2 == 0 else 0x55 for i in range(1024)])
    ping_ms = cmd(s, "PING")[1]

    results = {}
    for baud in BAUDS:
        if baud != 115200:
            cmd(s, f"BAUD {baud}")
            s.close()
            time.sleep(0.15)
            s = open_port(port, baud, timeout=2.0)
        ping_ms = cmd(s, "PING")[1]
        print(f"\n== {baud}（PING 往返 {ping_ms:.1f}ms）==")
        # 单页延迟（局部刷新）
    # 单页：发一页等 OK
        t0 = time.perf_counter()
        s.write(b"OLEDPAGE 3 *128\n" + solid[3 * 128:4 * 128])
        r = s.readline().decode(errors="replace").strip()
        one = (time.perf_counter() - t0) * 1000.0
        print(f"  单页停等 {one:.1f}ms  ({r})  → 固件侧 I2C 一页≈{one - ping_ms:.1f}ms")
        row = {}
        for name, fn in (("FRAME", send_frame), ("PAGE-W", send_pages_wait), ("PAGE-P", send_pages_pipe)):
            fn(s, checker)                       # 预热
            ts = []
            bad = 0
            for _ in range(10):
                ms, r = fn(s, checker)
                ts.append(ms)
                ok = (r == "OK") if isinstance(r, str) else all(x == "OK" for x in r)
                bad += 0 if ok else 1
            med = sorted(ts)[len(ts) // 2]
            row[name] = med
            print(f"  {name:7s} 整屏中位 {med:6.1f}ms → {1000.0 / med:5.1f} 帧/秒   最小 {min(ts):.1f} 最大 {max(ts):.1f}"
                  + ("" if bad == 0 else f"   异常响应 {bad} 次: {r}"))
            if bad:
                rc = 1
        results[baud] = row

    # 动画：FRAME 法连推 N 帧（460800）
    n = a.frames
    t0 = time.perf_counter()
    for i in range(n):
        ms, r = send_frame(s, moving_block(i))
        if r != "OK":
            print("  动画帧异常:", r); rc = 1
    dt = time.perf_counter() - t0
    print(f"\n动画：460800 下连推 {n} 帧用时 {dt:.2f}s → {n / dt:.1f} 帧/秒（含电脑端 Pillow 渲染）")

    # 回 115200
    cmd(s, "BAUD 115200")
    s.close()
    time.sleep(0.15)
    s = open_port(port, 115200, timeout=2.0)

    # 留一幅字在屏上，供人眼确认（用户早上看）
    msg = a.message.split("|") if a.message else ["AI 米卡", "aimika_bridge", "v0.2.6 OK"]
    sizes = [20, 14, 14][:len(msg)] + [14] * max(0, len(msg) - 3)
    send_frame(s, render(msg, sizes))
    if a.contrast is not None:
        cmd(s, f"OLEDCON {int(a.contrast, 16)}")
    print("RXCOUNT:", cmd(s, "RXCOUNT")[0])
    print("RST  :", cmd(s, "RSTINFO")[0])
    s.close()

    print("\n汇总（帧/秒，目标满屏 ≥ 8）：")
    print("  波特率   FRAME   PAGE-W   PAGE-P")
    for baud, row in results.items():
        print(f"  {baud:>6}  {1000 / row['FRAME']:6.1f}  {1000 / row['PAGE-W']:7.1f}  {1000 / row['PAGE-P']:7.1f}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
