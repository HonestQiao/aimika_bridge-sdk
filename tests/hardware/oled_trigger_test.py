#!/usr/bin/env python3
"""逐个重放 OLED 显示操作，每一步后目视检查屏显是否正常。

每做完一小段就推一幅全白当探针，由测试者目视判断屏显：
  正常   整屏均匀亮白
  条纹   只有左边一截是真的，右边是条纹
  全黑   整屏不亮
一旦发现不正常就停下，可试 OLEDINIT（复位脚 + 重新初始化）恢复，并记录结果。
不依赖摄像头：每个探针会提示你目视确认并键入状态（ok / stripes / dark）。

  python3 oled_trigger_test.py [--only 1,2,3,4]
"""
import argparse
import sys
import time

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)
from e1_serial import cmd, find_port, handshake  # noqa: E402
from e3_oled import send_frame  # noqa: E402
from e6_sensors import i2c  # noqa: E402
from oled_stress import vbus_avg  # noqa: E402

WHITE = b"\xFF" * 1024
BLACK = bytes(1024)


def health(s, label):
    """推一幅全白，请测试者目视判断。返回状态字符串：ok / stripes / dark。"""
    send_frame(s, WHITE)
    time.sleep(0.4)
    print(f"    [{label:14s}] 屏上现在是全白探针，请目视确认。", flush=True)
    while True:
        ans = input("    屏显状态？ok=正常 / stripes=条纹坏态 / dark=全黑 [ok]: ").strip().lower()
        if ans in ("", "ok", "o"):
            return "ok"
        if ans in ("stripes", "stripe", "s"):
            return "stripes"
        if ans in ("dark", "black", "d"):
            return "dark"
        print("    没听懂，请输入 ok / stripes / dark")


def try_recover(s):
    print("    → 试 OLEDINIT（复位脚 + 重新初始化）", cmd(s, "OLEDINIT", timeout=2.0)[0], flush=True)
    time.sleep(0.3)
    st = health(s, "init 之后")
    return st == "ok"


def run(exp, s):
    """返回 True = 屏还正常；False = 已经坏了"""
    if exp == 1:
        print("\n== 实验 1：对屏做 I2C 读（夜里第一次出问题前做过）==", flush=True)
        for k in range(3):
            for desc, w, n in (("写页址列址后读 8 字节", b"\x00\xB0\x00\x10", 8), ("只读 8 字节", b"", 8), ("发 0x40 后读 8 字节", b"\x40", 8)):
                d = i2c(s, 60, w, n)
                print(f"   第 {k + 1} 轮 {desc} → {d.hex().upper() if d else None}")
        return health(s, "读 9 次之后") == "ok"
    if exp == 2:
        print("\n== 实验 2：全白/全黑快速交替 20 次，中间读电流 ==", flush=True)
        for i in range(20):
            send_frame(s, WHITE); time.sleep(0.12); w = vbus_avg(s)
            send_frame(s, BLACK); time.sleep(0.12); b = vbus_avg(s)
            if (i + 1) % 4 == 0:
                print(f"   第 {i + 1:2d} 次时 全白 {w} 全黑 {b}")
                if health(s, f"交替 {i + 1} 次后") != "ok":
                    return False
        return True
    if exp == 3:
        print("\n== 实验 3：关屏/开屏 30 次，每次推全白 ==", flush=True)
        for i in range(30):
            cmd(s, "OLEDOFF"); cmd(s, "OLEDON"); send_frame(s, WHITE); time.sleep(0.3)
            if (i + 1) % 10 == 0 and health(s, f"开关 {i + 1} 次后") != "ok":
                return False
        return True
    if exp == 4:
        print("\n== 实验 4：对比度来回扫 ==", flush=True)
        for con in (207, 160, 128, 96, 64, 32, 64, 96, 128, 160, 207):
            cmd(s, f"OLEDCON {con}"); send_frame(s, WHITE); time.sleep(0.2)
            print(f"   对比度 {con}")
        return health(s, "扫完之后") == "ok"
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="1,2,3,4")
    a = ap.parse_args()
    b, s = handshake(find_port())
    if not s:
        print("板子不回话")
        return 3
    print("板子：", cmd(s, "HELLO")[0], "|", cmd(s, "RSTINFO")[0], flush=True)
    print("目视判断：每个探针后请看你手边的屏，键入 ok / stripes / dark", flush=True)
    base = health(s, "起始状态")
    if base != "ok":
        print(f"\n起始状态就不是正常的（{base}），先不做实验。")
        return 1
    culprit = None
    for e in [int(t) for t in a.only.split(",") if t.strip()]:
        if not run(e, s):
            culprit = e
            break
    print()
    if culprit is None:
        print("结论：以上实验做完屏都正常。")
    else:
        print(f"结论：实验 {culprit} 把屏带坏了。")
        print("   OLEDSTAT:", cmd(s, "OLEDSTAT")[0])
        time.sleep(3)
        health(s, "3 秒后再看")
        if try_recover(s):
            print("   复位脚 + 重新初始化能救回来")
        else:
            print("   复位脚 + 重新初始化救不回来（需要断电）")
    print("板子：", cmd(s, "RSTINFO")[0])
    s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
