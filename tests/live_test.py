#!/usr/bin/env python3
"""SDK 对真板子的回归（板子连着、固件 aimika_bridge v0.3 时手动跑）。

  python3 live_test.py                 # 不需要人配合的部分
  python3 live_test.py --interactive   # 加上需要人按按键、拿遥控器的部分
  python3 live_test.py --visual        # OLED 项推一幅全白，由你目视核对屏显

"""
import argparse
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from aimika_bridge import Aimika_bridge, Aimika_bridgeCommandError, songs  # noqa: E402
from aimika_bridge.rtttl import parse_rtttl  # noqa: E402

ok_all = True


def check(name, cond, detail=""):
    global ok_all
    ok_all &= bool(cond)
    print(f"  [{'OK' if cond else '失败'}] {name}  {detail}")
    return bool(cond)


def pins(b):
    r = b.board.command("PINS").split()
    return {k: int(v, 16) for k, v in (tok.split("=") for tok in r)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--interactive", action="store_true")
    ap.add_argument("--visual", action="store_true", help="OLED 推全白后由测试者目视核对")
    ap.add_argument("--fast-baud", action="store_true",
                    help="测 460800 高速档（默认跳过）")
    a = ap.parse_args()

    print("== 连接 ==")
    b = Aimika_bridge(a.port).connect()
    print("  ", repr(b), b.port)
    c_start = b.rx_counters()   # 基线：串口错误是上电累计值，末段用差值判本次有无新增
    check("协议 1", b.info["proto"] == 1, b.info)
    check("HELLO 带器件表", len(b.info["devices"]) >= 8, ", ".join(f"{d:02X}" for d in b.info["devices"]))
    check("HELLO 带启动模式", b.info.get("boot") in ("bootloader", "direct"), str(b.info.get("boot")))
    check("HELLO 器件表 = 现扫", b.info["devices"] == b.i2c_scan())
    r = b.ping_ms(50)
    check("延迟中位 < 20ms", r["median"] < 20, f"中位 {r['median']:.2f}ms 最大 {r['max']:.2f}ms")
    print("   复位取证:", b.reset_info())

    print("\n== LED ==")
    b.led.on()
    check("开：RA4 为低", pins(b)["A"] & 0x10 == 0)
    b.led.off()
    check("关：RA4 为高", pins(b)["A"] & 0x10 == 0x10)
    b.led.level(0.5)
    b.led.blink(300)
    b.led.off()

    print("\n== 声音 ==")
    with b.buzzer.tone(1000):
        check("蜂鸣器实测 1000Hz", b.buzzer.measure()["hz"] in range(990, 1010))
    time.sleep(0.05)
    check("离开 with 后停了", b.buzzer.measure()["hz"] == 0)
    b.buzzer.beep(2000, 100)
    time.sleep(0.15)        # 等 SP1 的 100ms beep 结束；量 SP2 要借 RC2，SP1 还响着会回 ERR 9 sp1 busy
    secs = b.speaker.play("t:d=4,o=5,b=240:e5,g5,c6,2c6", wait=False)   # 末音重复 C6 二分；SDK 解析器不支持纯时值token「2」
    check("扬声器第一个音符实测 659Hz", b.speaker.measure()["hz"] in range(650, 668), f"约 {secs:.2f}s")
    check("等放完", b.speaker.wait(timeout=5))
    for name in songs.SONGS:
        t = parse_rtttl(songs.SONGS[name])
        check(f"曲子 {name} 能下发（{len(t.notes)} 个音符，{t.duration_ms / 1000:.1f}s）",
              0 < b.speaker.play(name) < 120 and b.speaker.playing)
        b.board.tone_stop()
        time.sleep(0.05)

    print("\n== OLED ==")
    b.oled.clear().text("aimika_bridge SDK", 0, 0, size=20).text("固件 " + b.info["fw"], 0, 26, size=14).text("你好，米卡", 0, 44, size=14).show()
    if a.visual:
        print("   （屏上现在是全白探针，请目视核对：整屏均匀亮白为正常；右半条纹 / 全黑为坏态）", flush=True)
        b.board.oled_frame(b"\xFF" * 1024)
        time.sleep(2.0)
        b.oled.clear().text("aimika_bridge SDK", 0, 0, size=20).text("固件 " + b.info["fw"], 0, 26, size=14).text("你好，米卡", 0, 44, size=14).show()
    else:
        print("   （屏上应显示三行字：aimika_bridge SDK / 固件版本 / 你好，米卡；目视核对即可）", flush=True)
    from PIL import Image
    d = tempfile.mkdtemp()
    Image.new("RGB", (300, 200), (255, 128, 0)).save(os.path.join(d, "x.png"))
    b.oled.clear().image(os.path.join(d, "x.png")).show()
    time.sleep(0.3)
    b.oled.clear().show()

    print("\n== 按键 ==")
    st = b.buttons.state()
    check("此刻没有键按着", not any(st.values()), st)
    check("没有积压事件", b.buttons.events() == [])
    if a.interactive:
        print("   请在 20 秒内按几下板子上的键（五向键和确认键）…")
        t_end = time.time() + 20
        seen = []
        while time.time() < t_end:
            seen += b.buttons.events()
            time.sleep(0.05)
        check("收到按键事件", seen, seen)
        print("   请在 15 秒内按一下任意键…")
        check("wait() 等到了", b.buttons.wait(timeout=15) is not None)

    print("\n== 马达 ==")
    b.motor.run(300)
    check("转的时候 RB5 为高", pins(b)["B"] & 0x20 == 0x20)
    time.sleep(0.45)
    check("到点自停：RB5 为低", pins(b)["B"] & 0x20 == 0)

    print("\n== 红外 ==")
    if a.interactive:
        print("   请在 15 秒内拿 NEC 遥控器对着板子按一个键…")
        r = b.ir.wait(timeout=15)
        check("解出一帧", r is not None, f"地址 0x{r[0]:04X} 命令 0x{r[1]:02X}" if r else "")
    else:
        check("没动静时收不到帧", b.ir.capture(0.5) == [])

    print("\n== 传感器 ==")
    r = b.sensors(5)
    print("  ", r)
    check("SHT40 温度在 -10–60°C、湿度 0–100%", -10 <= r["sht40"]["temp_c"] <= 60 and 0 <= r["sht40"]["humidity"] <= 100)
    check("TCN75 与 SHT40 相差 5°C 以内", abs(r["tcn75"]["temp_c"] - r["sht40"]["temp_c"]) < 5)
    acc = r["imu"]["accel"]
    mag = (acc["x"] ** 2 + acc["y"] ** 2 + acc["z"] ** 2) ** 0.5
    check("加速度模长约 1g（板子水平静置）", 0.8 < mag < 1.2, f"{mag:.3f} g")
    bias = b.imu.calibrate(50)
    g = b.imu.read()["gyro"]
    check("校零后陀螺读数接近 0", max(abs(v) for v in g.values()) < 1.0, f"零偏 {bias} → {g}")
    check("四路电源电压合理", 4.0 < r["power"]["vbus"][0] < 5.5 and 0.05 < r["power"]["vbus"][2] < 0.3, r["power"]["vbus"])
    check("VDD 约 3.3V", 3.0 < r["adc"]["vdd"] < 3.6, r["adc"]["vdd"])
    li = b.light.read()
    check("光感有读数", 0 <= li["data0"] <= 0xFFFF, li)
    b.light.close()
    t = b.rtc.now()
    check("时钟能读", 2020 < t.year < 2100, t)

    print("\n== 存储、I2C、错误处理 ==")
    data = os.urandom(8000)
    b.board.sram_write(0x8000, data)
    check("SRAM 8000 字节往返", b.board.sram_read(0x8000, len(data)) == data)
    check("I2C：QMI8658 WHO_AM_I", b.board.i2c_xfer(0x6B, b"\x00", 1) == b"\x05")
    old = b.eeprom.read(0x100, 16)
    try:
        tag = b"0123456789abcdef"   # 16 字节中性数据（不含项目名，避免改名时字符串被加长越界）
        b.eeprom.write(0x100, tag)
        check("EEPROM 写读", b.eeprom.read(0x100, 16) == tag)
    finally:
        b.eeprom.write(0x100, old)
    try:
        b.board.i2c_xfer(0x20, b"\x00", 1)
        check("不存在的器件应报错", False)
    except Aimika_bridgeCommandError as e:
        check("不存在的器件报 ERR 3", e.code == 3, e.message)
    try:
        b.board.command("LED 5000")
        check("参数错应报错", False)
    except Aimika_bridgeCommandError as e:
        check("参数错报 ERR 2", e.code == 2)
    c0 = b.rx_counters()
    # 累计计数（自 boots 起），用与开头基线的差值判"本次运行无新增"，不用绝对值判 0。
    d_ovr = c0["ovr"] - c_start["ovr"]
    d_ferr = c0["ferr"] - c_start["ferr"]
    d_pdrop = c0["pdrop"] - c_start["pdrop"]
    check("这次运行没有新增串口出错", d_ovr == 0 and d_ferr == 0 and d_pdrop == 0,
          f"新增 ovr={d_ovr} ferr={d_ferr} pdrop={d_pdrop}（累计 {c0['ovr']}/{c0['ferr']}/{c0['pdrop']}）")
    b.stop_all()
    b.close()

    print("\n== 波特率 ==")
    if a.fast_baud:
        b = Aimika_bridge(a.port, baud=460800).connect()
        check("460800 连上", b.info["baud"] == 460800)
        r = b.ping_ms(30)
        print(f"   460800 往返中位 {r['median']:.2f}ms")
        t0 = time.perf_counter()
        for i in range(10):
            b.oled.fill(i & 1).show(force=True)
        fps = 10 / (time.perf_counter() - t0)
        check(f"整帧 {fps:.1f} 帧/秒（460800）", fps > 8)
        b.oled.clear().show()
        b.close()
        b2 = Aimika_bridge(a.port).connect()
        check("关掉后波特率回到 115200", b2.info["baud"] == 115200)
        b2.close()
    else:
        print("   [跳过] 460800 高速档仅用于动画帧率（默认 115200 已覆盖全部功能）")
        print("          需测请加 --fast-baud（可能失败，非功能缺陷）。")

    print("\n结果：", "全部通过" if ok_all else "有失败项")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
