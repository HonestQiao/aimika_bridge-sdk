"""命令行 ``aimika_bridge``。每条命令都支持 ``--json``，方便 AI 和脚本解析。"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time

from . import __version__, songs
from .firmware import flash_hint, hex_info
from .errors import Aimika_bridgeError, Aimika_bridgeFirmwareError, Aimika_bridgeTimeout
from .transport import DEFAULT_BAUD

EXIT_OK, EXIT_ERROR = 0, 1
_AUTO = object()                      # Out.item() 里"没有单独给 JSON 值"的记号


class Out:
    """同时积累给人看的文字和给程序的 JSON，最后按 --json 决定打印哪个。"""

    def __init__(self, as_json: bool):
        self.as_json = as_json
        self.lines: list[str] = []
        self.data: dict = {"ok": True}

    def line(self, text: str = "") -> None:
        self.lines.append(text)

    def put(self, **kv) -> None:
        self.data.update(kv)

    def item(self, label: str, value, key: str | None = None, raw=_AUTO) -> None:
        """写一行给人看的；给了 key 就同时记进 JSON（记 raw；没给 raw 就记 value 本身）。"""
        self.line(f"{label}：{value}")
        if key:
            self.data[key] = value if raw is _AUTO else raw

    def finish(self) -> None:
        if self.as_json:
            print(json.dumps(self.data, ensure_ascii=False, indent=2, default=str))
        else:
            print("\n".join(self.lines).rstrip())


def _common(p: argparse.ArgumentParser, suppress: bool = False) -> None:
    """这些全局选项放在子命令前后都行。suppress=True 时不在子命令里再写一遍默认值，
    否则子命令的默认值会盖掉写在子命令前面的 --sim/--json（argparse 的老毛病）。"""
    d = argparse.SUPPRESS if suppress else None
    p.add_argument("--port", help="串口，不给就自动找（或用环境变量 AIMIKA_BRIDGE_PORT）", default=d)
    p.add_argument("--baud", type=int, help=f"波特率，默认 {DEFAULT_BAUD}；动画可以试 460800",
                   default=argparse.SUPPRESS if suppress else DEFAULT_BAUD)
    p.add_argument("--sim", action="store_true", default=argparse.SUPPRESS if suppress else False,
                   help="不接板子，用模拟器")
    p.add_argument("--json", action="store_true", dest="as_json", default=argparse.SUPPRESS if suppress else False,
                   help="输出 JSON")


def _open(args) -> "Aimika_bridge":        # noqa: F821
    from .client import Aimika_bridge
    return Aimika_bridge(args.port, baud=args.baud, simulate=args.sim).connect()


def _hex(devs) -> str:
    return ",".join(f"{d:02X}" for d in devs)


# --------------------------------------------------------------------------- 各条命令
def cmd_ping(args, out: Out) -> int:
    with _open(args) as b:
        r = b.ping_ms(args.n)
        out.item("往返延迟", f"中位 {r['median']:.2f} ms（最小 {r['min']:.2f}，最大 {r['max']:.2f}，{r['n']} 次）",
                 "ping_ms", r)
        out.put(info=b.info, sim=args.sim)
    return EXIT_OK


def _boot_text(boot: str | None) -> str:
    return {"bootloader": "经 bootloader 启动（主界面显示 BL）",
            "direct": "默认启动（直接运行）"}.get(boot, "未知（固件未返回 boot 字段）")


def cmd_info(args, out: Out) -> int:
    with _open(args) as b:
        info = b.info
        devs = b.i2c_scan()
        rst = b.reset_info()
        out.item("固件", f"aimika_bridge v{info['fw']}（协议 {info['proto']}）", "fw", info["fw"])
        out.item("启动模式", _boot_text(info.get("boot")), "boot", info.get("boot"))
        out.item("串口", f"{b.port} @ {info['baud']}" if b.port else "模拟器", "port", b.port)
        out.item("运行时间", f"{info['up_ms'] / 1000:.1f} 秒", "uptime_ms", info["up_ms"])
        out.item("I2C 器件", f"{len(devs)} 个：{_hex(devs)}", "devices", devs)
        out.item("复位原因", f"{' '.join(rst['cause']) or '无记录'}（第 {rst['boots']} 次启动）", "reset", rst)
        out.put(baud=info["baud"], sim=args.sim)
    return EXIT_OK


def cmd_doctor(args, out: Out) -> int:
    steps = []
    ok_all = True

    def step(name: str, ok: bool, detail: str) -> None:
        nonlocal ok_all
        ok_all &= ok
        steps.append({"step": name, "ok": ok, "detail": detail})
        out.line(f"[{'OK' if ok else '!!'}] {name}：{detail}")

    step("Python", sys.version_info >= (3, 9), platform.python_version())
    try:
        import serial
        step("pyserial", True, serial.__version__)
    except ImportError as e:                                  # pragma: no cover
        step("pyserial", False, f"没装：{e}")
    try:
        import PIL
        step("Pillow", True, PIL.__version__)
    except ImportError as e:                                  # pragma: no cover
        step("Pillow", False, f"没装：{e}")
    from .client import Aimika_bridge
    from .fonts import font_name, load_font
    step("字体", True, font_name(load_font(16)) + "（中文）")
    if args.sim:
        step("模式", True, "模拟器（没有连真板子）")
    else:
        ports = Aimika_bridge.ports()
        aimika_bridge = [p for p in ports if p.is_aimika_bridge]
        step("串口", bool(aimika_bridge), "找到 AI 米卡：" + "；".join(p.describe() for p in aimika_bridge) if aimika_bridge
             else ("没有找到 AI 米卡" + (f"；其他串口：{'；'.join(p.device for p in ports)}" if ports else "")))
    try:
        with Aimika_bridge(args.port, baud=args.baud, simulate=args.sim) as b:
            info = b.info
            step("连接", True, f"{b.port or '模拟器'}，找到时波特率 {b.proto.link.baud}")
            step("固件", info["proto"] >= 1, f"aimika_bridge v{info['fw']}，协议 {info['proto']}"
                 + ("" if info["proto"] >= 1 else "（这个版本的 SDK 要协议 1，请重新烧录固件）"))
            step("启动模式", True, _boot_text(info.get("boot")))
            devs = b.i2c_scan()
            step("I2C 器件", len(devs) >= 8, f"{len(devs)} 个：{_hex(devs)}" + ("" if len(devs) >= 8 else "（应有 9 个）"))
            r = b.ping_ms(min(args.n, 50))
            step("延迟", r["median"] < 50, f"往返中位 {r['median']:.2f} ms（最大 {r['max']:.2f}）")
            rst = b.reset_info()
            step("复位记录", True, f"{' '.join(rst['cause']) or '无'}；第 {rst['boots']} 次启动")
            out.put(fw=info["fw"], proto=info["proto"], boot=info.get("boot"),
                    devices=devs, ping_ms=r, reset=rst, port=b.port)
    except Aimika_bridgeError as e:
        step("连接", False, str(e))
        out.put(error=str(e), error_type=type(e).__name__)
    if not args.sim:                                         # 连不上 / 固件太旧时，告诉人家去哪拿 hex
        hexinfo = hex_info()
        out.put(firmware_hex=hexinfo)
        out.line(flash_hint(hexinfo))
    out.put(steps=steps, healthy=ok_all, sim=args.sim)
    out.line("结论：" + ("一切正常" if ok_all else "有项目没通过，看上面标 !! 的行"))
    out.data["ok"] = ok_all
    return EXIT_OK if ok_all else EXIT_ERROR


def cmd_led(args, out: Out) -> int:
    with _open(args) as b:
        if args.what is None:
            out.item("用法", "aimika_bridge led on|off|blink [周期毫秒]|<0-100 亮度百分比>")
            return EXIT_ERROR
        w = args.what.lower()
        if w == "on":
            b.led.on()
        elif w == "off":
            b.led.off()
        elif w == "blink":
            b.led.blink(args.ms)
        else:
            try:
                v = float(w)
            except ValueError:
                out.item("看不懂", f"{args.what!r}：on / off / blink / 0–100")
                return EXIT_ERROR
            b.led.level(min(100.0, max(0.0, v)) / 100.0)
        out.put(led=args.what, sim=args.sim)
        out.item("LED", f"已设为 {args.what}" + (f"（周期 {args.ms} ms）" if w == "blink" else ""))
    return EXIT_OK


def _snap(args, b, out: Out) -> None:
    path = args.snapshot or ("aimika_bridge_oled.png" if args.sim else None)
    if path:
        b.oled.save(path)
        out.item("画面预览", os.path.abspath(path), "snapshot")


def cmd_oled(args, out: Out) -> int:
    if args.what is None:
        out.item("用法", "aimika_bridge oled clear | text <文字> [--x N --y N --size N] | image <图片> [--x --y --width --height] | "
                         "fill | contrast <0-255> | invert | on | off   （加 --snapshot a.png 存一张预览）")
        return EXIT_ERROR
    with _open(args) as b:
        w = args.what.lower()
        if w == "clear":
            b.oled.clear().show(force=True)
            out.item("OLED", "已清屏")
        elif w == "text":
            if not args.args:
                out.item("缺参数", "aimika_bridge oled text 你好")
                return EXIT_ERROR
            b.oled.clear().text(" ".join(args.args), x=args.x, y=args.y, size=args.size).show()
            out.item("OLED", f"显示 {' '.join(args.args)!r}（x={args.x} y={args.y} 字高 {args.size}）")
            _snap(args, b, out)
        elif w == "image":
            if not args.args:
                out.item("缺参数", "aimika_bridge oled image 图片.png")
                return EXIT_ERROR
            b.oled.clear().image(args.args[0], args.x, args.y, args.width, args.height, not args.no_dither).show()
            out.item("OLED", f"显示图片 {args.args[0]}")
            _snap(args, b, out)
        elif w == "fill":
            b.oled.fill().show(force=True)
            out.item("OLED", "全亮")
        elif w == "contrast":
            b.oled.contrast(int(args.args[0]) if args.args else 0x7F)
            out.item("对比度", int(args.args[0]) if args.args else 127)
        elif w == "invert":
            b.oled.invert(not args.args or args.args[0].lower() != "off")
            out.item("反显", "开" if (not args.args or args.args[0].lower() != "off") else "关")
        elif w == "on":
            b.oled.display(True)
            out.item("OLED", "开")
        elif w == "off":
            b.oled.display(False)
            out.item("OLED", "关")
        else:
            out.item("看不懂", f"{args.what!r}")
            return EXIT_ERROR
        out.put(oled=w, sim=args.sim)
    return EXIT_OK


def cmd_beep(args, out: Out) -> int:
    with _open(args) as b:
        audio = b.buzzer if args.dev == "buzzer" else b.speaker
        hz = args.hz or (1000 if args.dev == "buzzer" else 2000)
        audio.tone(hz, args.ms)
        out.item(f"{'蜂鸣器' if args.dev == 'buzzer' else '扬声器'}", f"{hz} Hz，{args.ms} ms")
        out.put(dev=args.dev, hz=hz, ms=args.ms, sim=args.sim)
        if args.wait and args.ms:
            time.sleep(args.ms / 1000.0)
    return EXIT_OK


def cmd_play(args, out: Out) -> int:
    with _open(args) as b:
        audio = b.buzzer if args.dev == "buzzer" else b.speaker
        seconds = audio.play(args.song, wait=False, semitones=args.key)
        out.item("播放", f"{args.song}（{args.dev}，约 {seconds:.1f} 秒）")
        out.put(song=args.song, dev=args.dev, seconds=round(seconds, 2), sim=args.sim)
        if args.wait:
            audio.wait(seconds + 2)
    return EXIT_OK


def cmd_songs(args, out: Out) -> int:
    for name, text in songs.SONGS.items():
        out.line(f"{name}：{text}")
    out.put(songs=dict(songs.SONGS))
    return EXIT_OK


def cmd_keys(args, out: Out) -> int:
    with _open(args) as b:
        if args.what == "wait":
            if args.timeout is not None:
                out.line(f"等按键（{' '.join(args.args) or '任意键'}，最多 {args.timeout:g} 秒）…按板子上的键")
            else:
                out.line("等按键（Ctrl-C 退出）…按板子上的键")
            if not args.as_json:
                sys.stdout.flush()
            name = b.buttons.wait_release(args.args or None, args.timeout) if args.release else \
                b.buttons.wait(args.args or None, args.timeout)
            if name is None:
                out.item("结果", "超时，没有按键", "key")
                out.put(pressed=False)
            else:
                out.item("结果", f"按下 {name}", "key")
                out.put(pressed=True)
        else:
            st = b.buttons.state()
            down = [n for n, v in st.items() if v]
            out.item("按着的键", "、".join(down) if down else "无", "pressed", down)
            out.put(state=st)
        out.put(sim=args.sim)
    return EXIT_OK


def cmd_motor(args, out: Out) -> int:
    with _open(args) as b:
        if args.ms == 0:
            b.motor.stop()
            out.item("马达", "停")
        else:
            b.motor.run(args.ms)
            out.item("马达", f"震 {args.ms} ms")
        out.put(ms=args.ms, sim=args.sim)
    return EXIT_OK


def cmd_ir(args, out: Out) -> int:
    with _open(args) as b:
        out.line(f"收红外 {args.timeout:g} 秒：请对着板子按遥控器…")
        if not args.as_json:
            sys.stdout.flush()
        frames = b.ir.capture(args.timeout)
        for addr, cmd, rep in frames:
            out.line("  重复码" if rep else f"  地址 0x{addr:04X}  命令 0x{cmd:02X}")
        out.item("帧数", len(frames), "frames")
        out.put(frames=[{"addr": a, "cmd": c, "repeat": r} for a, c, r in frames], sim=args.sim)
        if not frames:
            out.item("提示", "一帧都没收到：遥控器没对准、没电，或者不是 NEC 协议")
    return EXIT_OK


def cmd_raw(args, out: Out) -> int:
    with _open(args) as b:
        try:
            r = b.board.command(" ".join(args.args), timeout=args.timeout)
        except Aimika_bridgeError as e:
            out.item("应答", str(e), "response")
            out.put(ok=False, error=str(e), error_type=type(e).__name__)
            return EXIT_ERROR
        out.item("应答", "OK " + r if r else "OK", "response")
        out.put(sim=args.sim)
    return EXIT_OK


def cmd_sensors(args, out: Out) -> int:
    with _open(args) as b:
        r = b.sensors(args.imu)
        out.put(sensors=r, sim=args.sim)
        out.item("温湿度 SHT40", f"{r['sht40']['temp_c']} °C  {r['sht40']['humidity']} %RH")
        out.item("板温 TCN75", f"{r['tcn75']['temp_c']} °C")
        a, g = r["imu"]["accel"], r["imu"]["gyro"]
        out.item("加速度 (g)", f"x {a['x']:.3f}  y {a['y']:.3f}  z {a['z']:.3f}")
        out.item("陀螺 (°/s)", f"x {g['x']:.1f}  y {g['y']:.1f}  z {g['z']:.1f}   （没校零，静置时应接近 0）")
        out.item("电源电压 (V)", "  ".join(f"{v:.3f}" for v in r["power"]["vbus"]))
        out.item("板上时钟", r["rtc"]["now"].replace("T", " "))
        out.item("ADC", f"RA0 {r['adc']['ch0']}  RA2 {r['adc']['ch2']}  VDD≈{r['adc']['vdd']:.3f} V")
    return EXIT_OK


def cmd_light(args, out: Out) -> int:
    with _open(args) as b:
        if args.off:
            b.light.close()
            out.item("光感", "已关")
            out.put(light=None, sim=args.sim)
            return EXIT_OK
        r = b.light.read()                  # 第一次会自动开测量（红外 LED 100mA）
        out.put(light=r, sim=args.sim)
        out.item("光感", f"可见+红外 {r['data0']}  红外 {r['data1']}  接近检测 {r['prox']}")
        if not args.keep_on:
            b.light.close()                 # 默认读完就关：免得红外 LED 一直打脉冲
    return EXIT_OK


def cmd_rtc(args, out: Out) -> int:
    import datetime as dt
    with _open(args) as b:
        if args.set:
            t = b.rtc.set()
            out.put(rtc=t.isoformat(), sim=args.sim)
            out.item("板上时钟", "已按电脑时间对时 → " + t.strftime("%Y-%m-%d %H:%M:%S"))
        else:
            t = b.rtc.now()
            out.put(rtc=t.isoformat(), sim=args.sim)
            out.item("板上时钟", t.strftime("%Y-%m-%d %H:%M:%S"))
            out.item("电脑时间", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "   （对时：aimika_bridge rtc --set）")
    return EXIT_OK


# --------------------------------------------------------------------------- 入口
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="aimika_bridge", description="威芯米 AI 米卡命令行工具")
    ap.add_argument("--version", action="version", version=f"aimika_bridge {__version__}")
    _common(ap)
    sub = ap.add_subparsers(dest="cmd")

    def add(name, fn, help_text, **kw):
        p = sub.add_parser(name, help=help_text, description=help_text, **kw)
        _common(p, suppress=True)
        p.set_defaults(fn=fn)
        return p

    p = add("doctor", cmd_doctor, "自检：环境、串口、连接、固件、延迟、器件")
    p.add_argument("-n", type=int, default=30, help="延迟测几次")

    p = add("info", cmd_info, "板子信息：固件版本、启动模式、运行时间、器件、复位原因")

    p = add("ping", cmd_ping, "往返延迟")
    p.add_argument("-n", type=int, default=50, help="测几次")

    p = add("led", cmd_led, "LED：on / off / blink [周期ms] / 0–100 亮度")
    p.add_argument("what", nargs="?")
    p.add_argument("ms", nargs="?", type=int, default=1000)

    p = add("oled", cmd_oled, "OLED：text <文字> / image <图片> / clear / fill / contrast / invert / on / off")
    p.add_argument("what", nargs="?")
    p.add_argument("args", nargs="*")
    p.add_argument("--x", type=int, default=0)
    p.add_argument("--y", type=int, default=0)
    p.add_argument("--size", type=int, default=16, help="字高像素")
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--no-dither", action="store_true", help="图片不做抖动")
    p.add_argument("--snapshot", help="把画面存成 PNG 预览（模拟模式下默认存 aimika_bridge_oled.png）")

    p = add("beep", cmd_beep, "响一声：beep [频率] [毫秒]")
    p.add_argument("hz", nargs="?", type=int)
    p.add_argument("ms", nargs="?", type=int, default=200)
    p.add_argument("--dev", choices=("buzzer", "speaker"), default="speaker")
    p.add_argument("--wait", action="store_true", help="等它响完再退出")

    p = add("play", cmd_play, "放一首曲子：歌名 / RTTTL 文本 / .rtttl 文件")
    p.add_argument("song")
    p.add_argument("--dev", choices=("speaker", "buzzer"), default="speaker")
    p.add_argument("--wait", action="store_true", help="等它放完再退出")
    p.add_argument("--key", type=int, default=0, help="整体移调（半音数）")

    add("songs", cmd_songs, "列出自带的曲子")

    p = add("keys", cmd_keys, "按键：keys（看此刻）/ keys wait [名字] [--timeout 秒]")
    p.add_argument("what", nargs="?", default="state")
    p.add_argument("args", nargs="*")
    p.add_argument("--timeout", type=float)
    p.add_argument("--release", action="store_true", help="等松开而不是等按下")

    p = add("motor", cmd_motor, "马达：motor [毫秒，最多 2000] / motor 0 停")
    p.add_argument("ms", nargs="?", type=int, default=1000)

    p = add("ir", cmd_ir, "收红外（NEC 遥控器）")
    p.add_argument("--timeout", type=float, default=5.0, help="收多少秒")

    p = add("raw", cmd_raw, "直接发一条固件命令，例如 raw HELLO")
    p.add_argument("args", nargs="+")
    p.add_argument("--timeout", type=float)

    p = add("sensors", cmd_sensors, "把传感器读一遍：温湿度、板温、加速度、陀螺、电源电压、时钟、ADC")
    p.add_argument("-n", "--imu", type=int, default=10, help="加速度平均几次")

    p = add("light", cmd_light, "光感和接近检测（原始计数）；light --off 关掉")
    p.add_argument("--off", action="store_true", help="关掉测量")
    p.add_argument("--keep-on", action="store_true", help="读完不关测量")

    p = add("rtc", cmd_rtc, "板上时钟；rtc --set 按电脑时间对时")
    p.add_argument("--set", action="store_true", help="对时")
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_help()
        return EXIT_ERROR
    out = Out(args.as_json)
    try:
        return args.fn(args, out)
    except Aimika_bridgeFirmwareError as e:
        out.put(ok=False, error=str(e), error_type="firmware", firmware_hex=hex_info())
        out.line(str(e))
        out.line(flash_hint(hex_info()))
        return EXIT_ERROR
    except Aimika_bridgeTimeout as e:
        out.put(ok=False, error=str(e), error_type="timeout")
        out.line(f"板子没应答：{e}")
        return EXIT_ERROR
    except Aimika_bridgeError as e:
        out.put(ok=False, error=str(e), error_type="aimika_bridge")
        out.line(str(e))
        return EXIT_ERROR
    except KeyboardInterrupt:
        out.line("\n（已中断）")
        return 130
    except KeyError as e:                             # 歌名不存在之类
        out.put(ok=False, error=str(e.args[0]), error_type="bad_argument")
        out.line(str(e.args[0]))
        return EXIT_ERROR
    except ValueError as e:                           # 参数超出范围之类
        out.put(ok=False, error=str(e), error_type="bad_argument")
        out.line(f"参数不对：{e}")
        return EXIT_ERROR
    finally:
        out.finish()
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
