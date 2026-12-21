#!/usr/bin/env python3
"""E9：长稳测试。连续运行期间周期性做各类读写，全程盯复位、错误计数、延迟、红外噪声。

  每秒      PING
  每 10 秒  KEYS / 内部基准 ADC / TCN75 温度 / RXCOUNT
  每 30 秒  SRAM 4KB 写入读回比对
  每 60 秒  OLED：推一幅状态图（含已运行时间），请测试者目视确认屏显（正常 / 条纹坏态 / 全黑）；
            RSTINFO；红外 5 秒内的边沿数
任何异常都写进日志并以 !! 开头：板子复位（boots 或运行时间变化）、错误计数增加、数据不符、超时。
屏显好坏由测试者目视判断，异常手动记 !!。
掉线时每 2 秒重连一次，最多等 60 秒。

用法：python3 e9_soak.py [--minutes 120] [--log 路径]
"""
import argparse
import os
import statistics
import sys
import time

import serial

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from e1_serial import cmd, counters, find_port, handshake, open_port  # noqa: E402
from e3_oled import render, send_frame  # noqa: E402
from e8_ir import parse_irread  # noqa: E402

WATCH = ("ovr", "ferr", "tdrop", "ldrop", "pdrop")


class Soak:
    def __init__(self, log_path, minutes):
        self.f = open(log_path, "a", encoding="utf-8", buffering=1)
        self.minutes = minutes
        self.anomalies = 0
        self.pings = []
        self.pings_bad = 0
        self.sram_ok = 0
        self.sram_bad = 0
        self.ir_bursts = 0
        self.ir_edges = 0
        self.reconnects = 0
        self.oled_checks = 0
        self.last_ir_drop = None
        self.ir_base = None
        self.boots = None
        self.up_max = 0
        self.last_counters = None
        self.s = None
        self.port = None

    def log(self, msg):
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
        self.f.write(line + "\n")
        if msg.startswith("!!"):
            self.anomalies += 1
            print(line, flush=True)

    def connect(self):
        """连上板子并握手；失败返回 False"""
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                self.port = find_port()
                if self.port is None:
                    raise serial.SerialException("没有 MCP2221 串口")
                b, s = handshake(self.port)
                if s:
                    self.s = s
                    self.s.timeout = 2.0
                    return True
            except (serial.SerialException, OSError) as e:
                self.log(f"   连接失败：{e}")
            time.sleep(2.0)
        return False

    def hello(self):
        r = cmd(self.s, "RSTINFO", timeout=2.0)[0]
        h = cmd(self.s, "HELLO", timeout=2.0)[0]
        return r, h

    def check_reset(self, where):
        try:
            r, h = self.hello()
        except (serial.SerialException, OSError):
            return "lost"
        if not r.startswith("OK"):
            self.log(f"!! {where}：RSTINFO 响应异常 {r!r}")
            return "lost"
        boots = int(r.split("boots=")[1].split()[0])
        cause = r.split("cause=")[1].split(" prev=")[0]
        prev_up = r.split("prev=up:")[1].split()[0] if "prev=up:" in r else "?"
        up = int(h.split("up=")[1]) if "up=" in h else 0
        if self.boots is None:
            self.boots = boots
            self.up_max = up
            self.log(f"   起点：{r}  {h}")
            return "ok"
        if boots != self.boots:
            self.log(f"!! {where}：板子复位了。boots {self.boots}→{boots} 原因={cause} 上次运行了 {prev_up}ms。{r}")
            self.boots = boots
            self.up_max = up
            return "reset"
        if up + 60000 < self.up_max:             # 运行时间倒退超过 1 分钟
            self.log(f"!! {where}：运行时间倒退 {self.up_max}→{up}（boots 没变？）{r} {h}")
            return "reset"
        self.up_max = max(self.up_max, up)
        return "ok"

    def check_counters(self, where):
        try:
            c = counters(self.s)
        except (serial.SerialException, OSError):
            return
        if c["total"] < 0:
            self.log(f"   {where}：RXCOUNT 没读到")
            return
        if self.last_counters:
            for k in WATCH:
                if c[k] != self.last_counters[k]:
                    self.log(f"!! {where}：{k} {self.last_counters[k]}→{c[k]}")
            if c["total"] < self.last_counters["total"]:
                self.log(f"!! {where}：接收总数倒退 {self.last_counters['total']}→{c['total']}")
        self.last_counters = c

    def ping(self):
        try:
            r, ms = cmd(self.s, "PING", timeout=1.0)
        except (serial.SerialException, OSError):
            return "lost"
        if r.startswith("OK PONG"):
            self.pings.append(ms)
            return "ok"
        self.pings_bad += 1
        self.log(f"!! PING 异常响应 {r!r}")
        return "bad"

    def sensors(self):
        for line in ("KEYS", "ADC 63", "I2CTR 73 00 2", "ADC 61"):
            try:
                r = cmd(self.s, line, timeout=1.5)[0]
            except (serial.SerialException, OSError):
                return "lost"
            if not r.startswith("OK"):
                self.log(f"!! {line} → {r!r}")
                return "bad"
        v = int(cmd(self.s, "ADC 63")[0].split()[1])
        if not (300 <= v <= 340):
            self.log(f"!! 内部基准读数漂移：{v}（应在 319–320 附近）")
        return "ok"

    def sram_roundtrip(self, tag):
        try:
            data = bytes((i * 31 + tag) & 0xFF for i in range(4096))
            self.s.reset_input_buffer()
            self.s.write(b"SRAMW 20480 *4096\n" + data)
            r = self.s.readline().decode(errors="replace").strip()
            if r != "OK":
                self.sram_bad += 1
                self.log(f"!! SRAM 写入 → {r!r}")
                return "bad"
            self.s.reset_input_buffer()
            self.s.write(b"SRAMR 20480 4096\n")
            got = bytearray()
            self.s.timeout = 3.0
            while len(got) < 4096:
                d = self.s.read(4096 - len(got))
                if not d:
                    break
                got += d
            if bytes(got) != data:
                self.sram_bad += 1
                self.log(f"!! SRAM 读回不一致（{len(got)} 字节）")
                return "bad"
            self.sram_ok += 1
            return "ok"
        except (serial.SerialException, OSError):
            return "lost"

    def oled(self, frame_no, minutes):
        """推一幅状态图 → 请测试者目视确认屏显是否正常（正常 / 条纹 / 全黑）"""
        try:
            med = statistics.median(self.pings[-300:])
            ms, r = send_frame(self.s, render(["AI 米卡 长稳测试", f"已运行 {minutes} 分钟",
                                               f"PING {med:.1f} ms", time.strftime("%H:%M:%S")], [14, 14, 14, 14]))
            if r != "OK":
                self.log(f"!! OLED 状态帧 → {r!r}")
                return "bad"
            self.oled_checks += 1
            if self.oled_checks == 1:
                self.log("   OLED 状态帧已推；请目视核对屏显（正常 / 条纹坏态 / 全黑），异常手动记 !!")
            return "ok"
        except (serial.SerialException, OSError):
            return "lost"

    def _ir_drop(self, r):
        """IRREAD 里的 drop 是开机以来的累计数（v0.2 的 IRSTART 不清它）：返回这次比上次多了几个。"""
        d_all = int(r.split("drop=")[1]) if "drop=" in r else 0
        d = 0 if self.last_ir_drop is None else (d_all - self.last_ir_drop) & 0xFFFFFFFF
        self.last_ir_drop = d_all
        return d, d_all

    def ir(self):
        """5 秒内红外脚上的边沿数（没有遥控器时应为 0）。
        清缓冲之前先把里面剩的读出来：边沿要是在两次检查的间隙里来的，直接 IRSTART 就把它们扔了，
        时间戳是十六进制；v0.2 是 16 位（0.5µs 单位，65ms 回绕），v0.3 起是 8 位十六进制的 32 位数。"""
        try:
            pre = cmd(self.s, "IRREAD", timeout=1.0)[0]
            pe = parse_irread(pre)
            if pe is None:
                self.log(f"!! IRREAD → {pre!r}")
                return "bad"
            d_pre, d_all = self._ir_drop(pre)
            if self.ir_base is None:
                self.ir_base = d_all
                self.log(f"   红外累计丢弃数起点 {d_all}（开机以来的）；开始时缓冲里留着 {len(pe)} 条，丢弃 {d_pre}")
            elif pe or d_pre:
                self.ir_bursts += 1
                self.ir_edges += len(pe) + d_pre
                self.log(f"!! 红外：两次检查的间隙里来了边沿（缓冲里 {len(pe)} 条、新丢弃 {d_pre}），前几条 "
                         + " ".join(f"{t:X}/{lv}" for t, lv in pe[:6]))
            cmd(self.s, "IRSTART")
            time.sleep(5.0)
            r = cmd(self.s, "IRREAD", timeout=1.0)[0]
            e = parse_irread(r)
            if e is None:
                self.log(f"!! IRREAD → {r!r}")
                return "bad"
            d, _ = self._ir_drop(r)
            if e or d:
                self.ir_bursts += 1
                self.ir_edges += len(e) + d
                self.log(f"!! 红外脚在无遥控器时出现边沿：这 5 秒读到 {len(e)} 条，新丢弃 {d}，前几条 "
                         + " ".join(f"{t:X}/{lv}" for t, lv in e[:6]))
            return "ok"
        except (serial.SerialException, OSError):
            return "lost"

    def run(self):
        self.log(f"=== 长稳开始，计划 {self.minutes} 分钟 ===")
        if not self.connect():
            self.log("!! 一开始就连不上板子")
            return 1
        self.log(f"   OLEDINIT → {cmd(self.s, 'OLEDINIT', timeout=2.0)[0]}（对比度保持初始化默认值）")
        t_start = time.time()
        t_end = t_start + self.minutes * 60
        last = {"sensor": 0.0, "sram": 0.0, "oled": 0.0, "report": 0.0}
        frame_no = 0
        while time.time() < t_end:
            now = time.time()
            st = self.ping()
            if st != "ok":
                self.log("!! 通信中断，尝试重连")
                try:
                    self.s.close()
                except Exception:
                    pass
                self.reconnects += 1
                if not self.connect():
                    self.log("!! 重连失败，放弃")
                    return 1
                self.check_reset("重连后")
                time.sleep(1.0)
                continue
            if now - last["sensor"] >= 10:
                last["sensor"] = now
                if self.sensors() == "lost":
                    continue
                self.check_counters("10 秒例行")
            if now - last["sram"] >= 30:
                last["sram"] = now
                if self.sram_roundtrip(frame_no) == "lost":
                    continue
            if now - last["oled"] >= 60:
                last["oled"] = now
                if self.oled(frame_no, int((now - t_start) / 60)) == "lost":
                    continue
                frame_no += 1
                if self.check_reset("60 秒例行") == "lost":
                    continue
                self.check_counters("60 秒例行")
                if self.ir() == "lost":
                    continue
            if now - last["report"] >= 300:
                last["report"] = now
                recent = self.pings[-300:]
                self.log(f"   已运行 {(now - t_start) / 60:.0f} 分钟  PING 中位 {statistics.median(recent):.2f}ms 最大 {max(recent):.1f}ms  "
                         f"SRAM {self.sram_ok}/{self.sram_ok + self.sram_bad}  OLED 状态帧 {self.oled_checks} 次（目视）  异常 {self.anomalies}  重连 {self.reconnects}  "
                         f"红外边沿 {self.ir_edges}（{self.ir_bursts} 簇）")
                print(f"{time.strftime('%H:%M:%S')} 已运行 {(now - t_start) / 60:.0f} 分钟，异常 {self.anomalies}，PING 中位 {statistics.median(recent):.2f}ms", flush=True)
            time.sleep(max(0.0, 1.0 - (time.time() - now)))

        # 收尾
        r, h = self.hello()
        self.check_reset("结束时")
        c = counters(self.s)
        ps = self.pings
        summary = (f"=== 结束：{(time.time() - t_start) / 60:.1f} 分钟  PING {len(ps)} 次中位 {statistics.median(ps):.2f}ms "
                   f"p99 {sorted(ps)[int(len(ps) * 0.99)]:.2f}ms 最大 {max(ps):.1f}ms 失败 {self.pings_bad}  "
                   f"SRAM 往返 {self.sram_ok} 次成功 {self.sram_bad} 次失败  重连 {self.reconnects}  异常记录 {self.anomalies}  "
                   f"红外边沿 {self.ir_edges}（{self.ir_bursts} 簇）  OLED 状态帧 {self.oled_checks} 次（目视）\n   {r}\n   {h}\n   计数 {c}")
        self.log(summary)
        print(summary, flush=True)
        # 给用户留一幅字
        sys.path.insert(0, __file__.rsplit("/", 1)[0])
        try:
            from e3_oled import render, send_frame
            send_frame(self.s, render(["AI 米卡", "aimika_bridge v1.0.0", "长稳测试结束", time.strftime("%Y-%m-%d %H:%M")], [20, 13, 14, 14]))
        except Exception as e:  # noqa: BLE001
            self.log(f"   留字失败 {e}")
        try:
            self.s.close()
        except Exception:
            pass
        return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=120)
    ap.add_argument("--log", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                   time.strftime("soak_%Y%m%d_%H%M.log")))
    a = ap.parse_args()
    rc = Soak(a.log, a.minutes).run()
    print("exit", rc, flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
