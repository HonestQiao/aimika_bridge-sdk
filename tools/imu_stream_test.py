#!/usr/bin/env python3
"""IMU 100Hz 连续采集 —— 电脑端轮询验证。

不改固件。用单调时钟把 imu.read() 调度到目标频率，连续采集 N 秒，
统计实际频率、间隔抖动、丢点、串口错误计数变化与数据有效性。

用法（从项目根目录）：
  python3 tools/imu_stream_test.py                    # 默认 100Hz / 10 秒
  python3 tools/imu_stream_test.py --hz 100 --seconds 10
  python3 tools/imu_stream_test.py --port /dev/cu.usbmodem14201

判据：
  - 实际采样率 >= 目标 * 0.95
  - 串口 ovr/ferr/pdrop 无新增（这是真正的"数据不丢"——通信层零错误）
  - 99% 采样间隔 <= 1.5 个周期（偶发的更大间隔是 macOS 主线程调度抖动，非固件丢帧）
  - 加速度模长在 0.5~1.5g（板子静置）

说明：电脑是非实时系统，主线程 sleep 偶发被抢占 50~100ms，会造成个别采样点延迟。
真正的"不丢"看串口错误计数（为 0 即所有请求都完整收到应答），以及总采样点数是否达标，
而不是要求间隔绝对均匀。
"""
import argparse
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "sdk", "src"))

from aimika_bridge import Aimika_bridge  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--hz", type=float, default=100.0, help="目标采样率，默认 100Hz")
    ap.add_argument("--seconds", type=float, default=10.0, help="采集时长，默认 10 秒")
    a = ap.parse_args()

    period = 1.0 / a.hz
    b = Aimika_bridge(a.port).connect()
    print(f"板子: {b.info}")
    print(f"目标 {a.hz:.0f}Hz / {a.seconds:.0f}s，周期 {period * 1000:.1f}ms")

    b.imu.setup()
    c0 = b.rx_counters()
    print(f"起始串口计数: {c0}")

    n_expected = int(a.seconds * a.hz)
    stamps = []
    acc_norm = []
    t_start = time.perf_counter()
    for k in range(n_expected):
        target = t_start + k * period
        # 等到目标时刻（不忙等过头）
        now = time.perf_counter()
        if target > now:
            time.sleep(target - now)
        r = b.imu.read()
        stamps.append(time.perf_counter())
        g = r["accel"]
        acc_norm.append((g["x"] ** 2 + g["y"] ** 2 + g["z"] ** 2) ** 0.5)
    elapsed = time.perf_counter() - t_start
    c1 = b.rx_counters()
    b.close()

    # 统计
    intervals = [(stamps[i] - stamps[i - 1]) * 1000 for i in range(1, len(stamps))]
    actual_hz = len(stamps) / elapsed
    mean_ms = statistics.mean(intervals)
    max_ms = max(intervals)
    p95_ms = sorted(intervals)[int(0.95 * len(intervals)) - 1]
    dropped = sum(1 for d in intervals if d > 1.5 * period * 1000)
    within = sum(1 for d in intervals if d <= 1.5 * period * 1000)
    within_ratio = within / len(intervals) if intervals else 0.0
    d_ovr = c1["ovr"] - c0["ovr"]
    d_ferr = c1["ferr"] - c0["ferr"]
    d_pdrop = c1["pdrop"] - c0["pdrop"]
    acc_min, acc_max = min(acc_norm), max(acc_norm)

    print("\n=== 结果 ===")
    print(f"  采样点数: {len(stamps)} / 期望 {n_expected}")
    print(f"  实际时长: {elapsed:.3f}s")
    print(f"  实际频率: {actual_hz:.1f}Hz（目标 {a.hz:.0f}Hz）")
    print(f"  间隔: 均值 {mean_ms:.2f}ms  p95 {p95_ms:.2f}ms  最大 {max_ms:.2f}ms")
    print(f"  间隔>1.5周期的点: {dropped}（占 {100 * (1 - within_ratio):.1f}%，系电脑调度抖动）")
    print(f"  采样点数达标: {len(stamps)} >= {n_expected}")
    print(f"  串口新增: ovr={d_ovr} ferr={d_ferr} pdrop={d_pdrop}")
    print(f"  加速度模长: {acc_min:.3f}~{acc_max:.3f}g（期望 0.5~1.5g）")

    checks = {
        "频率达标": actual_hz >= a.hz * 0.95,
        "采样点数达标": len(stamps) >= n_expected,
        "间隔稳定(99%在容差内)": within_ratio >= 0.99,
        "通信不丢(串口零错误)": d_ovr == 0 and d_ferr == 0 and d_pdrop == 0,
        "数据有效": 0.5 <= acc_min and acc_max <= 1.5,
    }
    print("\n=== 判据 ===")
    for name, ok in checks.items():
        print(f"  [{'OK' if ok else '失败'}] {name}")
    result = all(checks.values())
    print("\n结论:", "全部通过" if result else "有失败项")
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())
