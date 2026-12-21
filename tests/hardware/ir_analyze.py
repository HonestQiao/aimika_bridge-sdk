#!/usr/bin/env python3
"""分析 ir_live_assistant.py 采集的完整边沿数据，识别协议并尝试解码。

用法：
  python3 ir_analyze.py                      # 自动找最新的 ir_edges_*.txt
  python3 ir_analyze.py <ir_edges文件>       # 指定文件

输入文件：每行 "时间戳十六进制/电平"，由 ir_live_assistant.py 写出。
固件时间戳是 0.5µs 分辨率，本脚本统一换算成 µs 后分析。
"""
import glob
import os
import sys
from collections import Counter

TICK_US = 0.5  # 固件时间戳单位


def load(edges_file):
    edges = []
    with open(edges_file, encoding="ascii") as f:
        for line in f:
            line = line.strip()
            if not line or "/" not in line:
                continue
            t, lv = line.split("/")
            edges.append((int(t, 16) * TICK_US, int(lv)))
    return edges


def pulses_of(edges):
    """边沿序列 -> [(电平, 时长µs), ...]"""
    out = []
    for i in range(len(edges) - 1):
        d = edges[i + 1][0] - edges[i][0]
        if 0 < d < 500000:
            out.append((edges[i][1], d))
    return out


def cluster(values, tol=0.15):
    """把时长值聚成若干簇，返回 [(中心值, 个数), ...]。"""
    if not values:
        return []
    vals = sorted(values)
    groups = [[vals[0]]]
    for v in vals[1:]:
        center = sum(groups[-1]) / len(groups[-1])
        if abs(v - center) <= max(tol * center, 30):
            groups[-1].append(v)
        else:
            groups.append([v])
    return [(round(sum(g) / len(g)), len(g)) for g in groups]


def main():
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        here = os.path.dirname(os.path.abspath(__file__))
        files = sorted(glob.glob(os.path.join(here, "shots", "ir_edges_*.txt")))
        if not files:
            print("没找到 ir_edges_*.txt —— 先用更新后的 ir_live_assistant.py 跑一次")
            return 1
        path = files[-1]
    print(f"分析文件：{path}")
    edges = load(path)
    print(f"边沿数：{len(edges)}")
    if len(edges) < 3:
        print("边沿太少，无法分析")
        return 1

    pulses = pulses_of(edges)
    print(f"脉冲数：{len(pulses)}")

    lows = [d for lv, d in pulses if lv == 0]
    highs = [d for lv, d in pulses if lv == 1]
    print("\n低电平脉冲时长簇（µs:个数）:", cluster(lows))
    print("高电平脉冲时长簇（µs:个数）:", cluster(highs))

    # 找引导码：异常长的低脉冲
    long_lows = [(i, d) for i, (lv, d) in enumerate(pulses) if lv == 0 and d > 1500]
    print(f"\n疑似引导码（低>1500µs）: {len(long_lows)} 处")
    for i, d in long_lows[:10]:
        next_h = pulses[i + 1][1] if i + 1 < len(pulses) else None
        print(f"  脉冲#{i}: 低 {d}µs + 高 {next_h}µs")

    # 统计每帧位数：从每个引导码后数固定低脉冲的个数
    low_cluster = cluster(lows)
    if low_cluster:
        # 取出现次数最多的低脉冲时长作为"位低"基准
        bit_low = max(low_cluster, key=lambda x: x[1])[0]
        print(f"\n位低基准：{bit_low}µs")
        for idx, (i, d) in enumerate(long_lows[:10]):
            # 从引导后开始数，直到下一个引导或太长的间隔
            cnt = 0
            j = i + 2  # 跳过引导的低+高
            while j < len(pulses) - 1:
                lv, dur = pulses[j]
                if lv == 0 and dur > 1500:
                    break  # 下一个引导
                if lv == 0 and abs(dur - bit_low) <= max(0.2 * bit_low, 50):
                    cnt += 1
                j += 2
                if cnt > 300:
                    break
            print(f"  引导#{idx} 后约 {cnt} 位")

    # 打印前 60 个脉冲，供人工核对帧格式
    print("\n前 60 个脉冲（电平,时长µs）:")
    for k, (lv, d) in enumerate(pulses[:60]):
        print(f"  {k:3d}: lv={lv} {d:5.0f}µs")

    return 0


if __name__ == "__main__":
    sys.exit(main())
