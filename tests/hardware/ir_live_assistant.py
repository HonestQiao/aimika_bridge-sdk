#!/usr/bin/env python3
"""红外遥控器实测助手 —— aimika_bridge 发布版可用（不依赖诊断命令）。

你自己运行，脚本全程在终端提示你该做什么，并自动把过程写进日志。

用法：
  python3 tests/ir_live_assistant.py
  python3 tests/ir_live_assistant.py --seconds 45   # 改窗口时长

脚本会依次：
  1. 自检：NEC 解码器、板子连接、RB0 电平
  2. 提示你准备遥控器，按【回车】后才开始计时（按回车前不要按键）
  3. 倒计时 3-2-1，明确喊"现在开始按"
  4. 采集期间每 5 秒报一次进度（剩余时间 + 已收边沿数）
  5. 结束即解码，打印每个按键的地址/命令码
  6. 自动写日志：shots/ir_live_时间戳.log 和 shots/ir_live_latest.log

跑完回来告诉我，我读日志分析结果。
"""
import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from e1_serial import cmd, find_port, handshake  # noqa: E402
import irdecode  # noqa: E402

SHOTS = os.path.join(HERE, "shots")


class Logger:
    """同时输出到终端和日志文件，每行带时间戳。"""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "w", encoding="utf-8")

    def __call__(self, msg):
        line = time.strftime("[%H:%M:%S] ") + str(msg)
        print(line, flush=True)
        self.f.write(line + "\n")
        self.f.flush()

    def close(self):
        self.f.close()


def parse_irread(r):
    """'OK 1234/1,5678/0 drop=0' -> [(t, level), ...]"""
    if not r.startswith("OK"):
        return None
    body = r[3:].split(" drop=")[0].strip()
    if body == "none":
        return []
    out = []
    for item in body.split(","):
        t, lv = item.split("/")
        out.append((int(t, 16), int(lv)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--seconds", type=float, default=30.0, help="采集窗口秒数，默认 30")
    a = ap.parse_args()

    os.makedirs(SHOTS, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    log = Logger(os.path.join(SHOTS, f"ir_live_{ts}.log"))
    latest = os.path.join(SHOTS, "ir_live_latest.log")

    try:
        log("=" * 58)
        log("红外遥控器实测助手（aimika_bridge 发布版）")
        log("=" * 58)

        st = irdecode.selftest()
        log(f"自检 1/3：NEC 解码器 {'OK' if st else '失败'}")

        b, s = handshake(a.port or find_port())
        if not s:
            log("自检 2/3：板子不回话 —— 检查串口占用/供电后重试")
            return 3
        log("自检 2/3：板子已连接")
        log("  " + cmd(s, "HELLO")[0])

        pins = cmd(s, "PINS")[0]
        rb0 = int(pins.split("B=")[1].split()[0], 16) & 1
        log(f"自检 3/3：RB0 空闲电平 = {rb0}（1=正常，红外接收头空闲应为高）")
        if rb0 != 1:
            log("  ⚠ RB0 为低，接收头可能未供电或被遮挡，实测前请检查")

        print()
        print("========== 请你配合 ==========")
        print("  1. 拿起 TCL 空调遥控器，确认有电池")
        print("  2. 遥控器顶端对准板子上的红外接收头，距离 2~10 厘米，中间无遮挡")
        print("  3. 准备好后在这里按【回车】—— 计时从回车后才开始")
        print("     （按回车前先不要按遥控器）")
        print("==============================")
        input(">>> 准备好后按回车开始：")
        log("用户确认就绪，开始倒计时")

        for i in (3, 2, 1):
            log(f"倒计时 {i} …")
            time.sleep(1)

        log("★★ 现在开始按遥控器！★★")
        log("   连续按几个不同键：开关 / 温度+ / 温度- / 模式，每个键按 2~3 下")
        log(f"   采集窗口 {a.seconds:.0f} 秒，请抓紧时间")

        cmd(s, "IRSTART")
        t0 = time.time()
        t_end = t0 + a.seconds
        edges = []
        next_report = t0 + 5
        while time.time() < t_end:
            e = parse_irread(cmd(s, "IRREAD", timeout=0.5)[0])
            if e:
                edges += e
                if len(edges) > 5000:
                    edges = edges[-5000:]
            now = time.time()
            if now >= next_report:
                log(f"  进度：已过 {now - t0:.0f}s，剩余 {t_end - now:.0f}s，已收 {len(edges)} 个边沿")
                next_report += 5
            time.sleep(0.01)

        log(f"采集结束：共收到 {len(edges)} 个边沿")
        # 完整边沿数据单独存文件（十六进制时间戳/电平，一行一个），供协议分析
        edges_path = os.path.join(SHOTS, f"ir_edges_{ts}.txt")
        with open(edges_path, "w", encoding="ascii") as ef:
            for t, lv in edges:
                ef.write(f"{t:X}/{lv}\n")
        log(f"完整边沿数据已存：{edges_path}")
        if not edges:
            log("结论：一个边沿都没收到 —— 遥控器没对准 / 没电池 / 接收头问题")
        else:
            log("前 20 个边沿（时间戳十六进制/电平）："
                + ", ".join(f"{t:X}/{lv}" for t, lv in edges[:20]))
            # 固件时间戳是 0.5µs 计数，irdecode 期望微秒 → 除以 2
            edges_us = [(t // 2, lv) for t, lv in edges]
            frames = irdecode.decode_edges(edges_us)
            log(f"NEC 解码（已换算 µs）：解出 {len(frames)} 帧")
            for idx, (addr, c, rep) in enumerate(frames[:30], 1):
                log(f"  帧 {idx}: " + ("重复码" if rep else f"地址 0x{addr:04X} 命令 0x{c:02X}"))
            if not frames:
                log("  NEC 未解出帧 —— 空调遥控器常用非标准协议，把原始边沿发我分析")

        log("RST: " + cmd(s, "RSTINFO")[0])
        s.close()
        log("日志已保存：" + log.path)
        log("请把日志路径告诉我，我来分析结果。")
        return 0
    finally:
        log.close()
        try:
            shutil.copyfile(log.path, latest)
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
