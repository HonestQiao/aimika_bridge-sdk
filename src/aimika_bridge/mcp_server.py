"""aimika_bridge MCP 服务器 —— 把 AI 米卡的能力暴露成 MCP 工具。

设计：所有工具都是对 SDK 统一入口 `Aimika_bridge` 的薄封装，与 CLI/Skill 共用同一套核心，
不重复实现任何协议或业务逻辑。

启动（stdio，供 MCP 客户端拉起）：
    aimika_bridge-mcp                      # 连真板
    AIMIKA_BRIDGE_SIM=1 aimika_bridge-mcp   # 模拟器模式，无板子也能演示/验证

配置示例（MCP 客户端的 mcpServers）：
    {"mcpServers": {"aimika_bridge": {"command": "/abs/path/aimika_bridge-sdk/.venv/bin/aimika_bridge-mcp"}}}
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer

from . import __version__, songs
from .client import Aimika_bridge

# 惰性连接：server 启动时不碰串口（毫秒级完成工具注册），首次工具调用时才连。
# 连接建立后所有工具复用同一实例，避免每次调用重新握手（串口只能独占一个客户端）。
_board: Aimika_bridge | None = None


def _connect() -> Aimika_bridge:
    global _board
    if _board is not None and (not _board.connected or not _board.proto.link.is_open):
        _board = None
    if _board is None:
        simulate = os.environ.get("AIMIKA_BRIDGE_SIM", "").lower() in ("1", "true", "yes")
        try:
            _board = Aimika_bridge(simulate=simulate).connect()
        except Exception as exc:
            raise RuntimeError(f"板子未连接：{type(exc).__name__}: {exc}") from exc
    return _board


def _audio(b: Aimika_bridge, device: str):
    if device not in ("speaker", "buzzer"):
        raise ValueError("device 只能是 speaker 或 buzzer")
    return b.buzzer if device == "buzzer" else b.speaker


def _ok(data: dict) -> str:
    """统一返回 JSON 文本，便于智能体解析。"""
    return json.dumps(data, ensure_ascii=False, default=str)


@asynccontextmanager
async def _lifespan(server: MCPServer):
    # 不在此处连串口：握手要数秒，会拖慢工具注册窗口。
    # 连接延迟到首次工具调用（_connect），此处只负责退出时清理。
    global _board
    yield server
    if _board is not None:
        try:
            _board.close()
        except Exception:
            pass
        _board = None


server = MCPServer(
    name="aimika_bridge",
    version=__version__,
    instructions="威芯米 AI 米卡开发板的控制工具。自检、传感器与光照、中文显示到 OLED、LED、声音、按键、红外、马达、时钟、EEPROM、I2C/ADC 与固件原始命令。",
    lifespan=_lifespan,
)


# --------------------------------------------------------------------------- 状态与自检
@server.tool()
def board_info() -> str:
    """板子信息：固件版本、协议、启动模式（bootloader/direct）、运行时间、器件地址、复位原因。"""
    b = _connect()
    return _ok({"fw": b.info.get("fw"), "proto": b.info.get("proto"),
                "boot": b.info.get("boot"),
                "uptime_ms": b.uptime_ms, "devices": b.i2c_scan(),
                "reset": b.reset_info(), "port": b.port, "simulate": b._simulate})


@server.tool()
def doctor() -> str:
    """自检：环境、串口、连接、固件、I2C 器件、延迟与健康结论，返回结构化 JSON。"""
    import platform
    import PIL
    import serial
    from .fonts import font_name, load_font

    steps = []
    ok_all = True

    def step(name: str, ok: bool, detail: str) -> None:
        nonlocal ok_all
        ok_all &= ok
        steps.append({"step": name, "ok": ok, "detail": detail})

    step("Python", True, platform.python_version())
    step("pyserial", True, serial.__version__)
    step("Pillow", True, PIL.__version__)
    step("字体", True, font_name(load_font(16)) + "（中文）")
    b = _connect()
    step("串口", True, f"{b.port or '模拟器'} @ {b.proto.link.baud}")
    info = b.info
    step("固件", info.get("proto", 0) >= 1, f"v{info.get('fw')}，协议 {info.get('proto')}")
    boot = {"bootloader": "经 bootloader 启动", "direct": "默认启动"}.get(info.get("boot"), "未知")
    step("启动模式", True, boot)
    devs = b.i2c_scan()
    step("I2C 器件", len(devs) >= 8, f"{len(devs)} 个：{','.join(f'{d:02X}' for d in devs)}")
    r = b.ping_ms(10)
    step("延迟", r["median"] < 50, f"中位 {r['median']:.2f} ms")
    step("复位记录", True, str(b.reset_info()))
    return _ok({"steps": steps, "healthy": ok_all, "ok": ok_all})


@server.tool()
def ping(n: int = 20) -> str:
    """往返延迟统计（min/median/max/n），n 为测量次数（1–100）。"""
    return _ok(_connect().ping_ms(max(1, min(int(n), 100))))


@server.tool()
def rx_counters() -> str:
    """串口接收计数：total、溢出、帧错、丢包统计。"""
    return _ok(_connect().rx_counters())


@server.tool()
def board_reset() -> str:
    """软复位板子（之后波特率回到 115200，MCP 下次调用重新握手）。"""
    global _board
    b = _connect()
    try:
        b.board.reset()
    finally:
        b.close()
        _board = None
    return _ok({"reset": True})


# --------------------------------------------------------------------------- 传感器
@server.tool()
def read_sensors() -> str:
    """读取全部传感器：温湿度(SHT40)、板温、加速度、陀螺、电源电压、RTC、ADC。"""
    return _ok(_connect().sensors())


@server.tool()
def temperature_humidity() -> str:
    """读取 SHT40 的温度(°C)与相对湿度(%RH)，比 read_sensors 更快。"""
    b = _connect()
    t, h = b.sht40.read()
    return _ok({"temp_c": t, "humidity": h})


@server.tool()
def read_light() -> str:
    """读取光照与接近传感器（RPR-0521RS）：data0 可见光+红外、data1 红外、prox 接近检测，均为原始计数；读完即关测量。"""
    b = _connect()
    try:
        return _ok(b.light.read())
    finally:
        b.light.close()


@server.tool()
def light_close() -> str:
    """关闭光感测量（红外 LED 不再打脉冲）。"""
    _connect().light.close()
    return _ok({"closed": True})


@server.tool()
def imu_calibrate(samples: int = 100) -> str:
    """板子静置时校准六轴陀螺零偏，返回三轴零偏 (°/s)。"""
    return _ok({"bias": _connect().imu.calibrate(max(1, min(int(samples), 1000)))})


@server.tool()
def power_detail() -> str:
    """PAC1954 器件 ID 与四路分流电压。"""
    b = _connect()
    return _ok({"id": b.power.id(), "sense_volts": b.power.sense_volts()})


@server.tool()
def adc_read(channel: int = 0) -> str:
    """读取片上 ADC 原始值与换算电压。通道 0=RA0，2=RA2，62=内部基准。"""
    b = _connect()
    raw = b.adc.read(channel)
    return _ok({"channel": channel, "raw": raw, "volts": round(raw * b.adc.vdd() / 1024, 4)})


# --------------------------------------------------------------------------- OLED
@server.tool()
def oled_text(text: str, x: int = 0, y: int = 0, size: int = 16) -> str:
    """在 OLED 上显示一行文字（覆盖当前画面并立即刷新）。x/y 为像素坐标，size 为字高。"""
    b = _connect()
    b.oled.text(text, x=x, y=y, size=size).show()
    return _ok({"shown": text, "x": x, "y": y, "size": size})


@server.tool()
def oled_image(path: str, x: int = 0, y: int = 0, width: int = 0, height: int = 0,
               dither: bool = True) -> str:
    """在 OLED 上显示图片文件（path 为 MCP 服务器所在机器的路径）；width/height 为 0 表示保持等比。"""
    b = _connect()
    b.oled.clear().image(path, x, y, width or None, height or None, dither).show()
    return _ok({"image": path, "x": x, "y": y, "width": width, "height": height})


@server.tool()
def oled_clear() -> str:
    """清空 OLED 屏幕。"""
    _connect().oled.clear().show()
    return _ok({"cleared": True})


@server.tool()
def oled_contrast(value: int = 127) -> str:
    """设置 OLED 对比度（0–255，上电默认 127）。"""
    _connect().oled.contrast(value)
    return _ok({"contrast": value})


@server.tool()
def oled_invert(on: bool = True) -> str:
    """设置 OLED 反显开关。"""
    _connect().oled.invert(on)
    return _ok({"invert": on})


@server.tool()
def oled_display(on: bool = True) -> str:
    """打开或关闭 OLED 显示。"""
    _connect().oled.display(on)
    return _ok({"display": on})


@server.tool()
def show_env_panel() -> str:
    """一次读取温度、湿度、光照，并用中文三行显示到 OLED（温度/湿度/亮度），返回读数。"""
    b = _connect()
    t, h = b.sht40.read()
    try:
        light = b.light.read()
        b.oled.clear().text(f"温度 {t:.1f} C", 0, 2, 16) \
                      .text(f"湿度 {h:.0f} %", 0, 22, 16) \
                      .text(f"亮度 {light['data0']}", 0, 42, 16).show()
    finally:
        b.light.close()
    return _ok({"temp_c": t, "humidity": h, "light": light, "shown_on_oled": True})


@server.tool()
def show_temperature_humidity() -> str:
    """一键把温湿度读到 OLED 显示（中文两行：温度、湿度），返回读数。"""
    b = _connect()
    t, h = b.sht40.read()
    b.oled.clear().text(f"温度 {t:.1f} C", 0, 8, 16).text(f"湿度 {h:.0f} %", 0, 36, 16).show()
    return _ok({"temp_c": t, "humidity": h, "shown_on_oled": True})


# --------------------------------------------------------------------------- LED、声音、马达
@server.tool()
def led(mode: str, value: int = 500) -> str:
    """LED1 控制。mode: on / off / blink（value 为周期毫秒）/ level（value 为 0–100 亮度百分比）/ raw（0–1023）。"""
    b = _connect()
    m = mode.lower()
    if m == "on":
        b.led.on()
    elif m == "off":
        b.led.off()
    elif m == "blink":
        b.led.blink(value)
    elif m == "level":
        b.led.level(min(100.0, max(0.0, float(value))) / 100.0)
    elif m == "raw":
        b.led.raw(value)
    else:
        raise ValueError("mode 只能是 on / off / blink / level / raw")
    return _ok({"mode": m, "value": value})


@server.tool()
def set_led(brightness: int) -> str:
    """设置板载 LED1 亮度（固件原始值），0=最亮，1023=熄灭。"""
    _connect().led.raw(brightness)
    return _ok({"brightness": brightness})


@server.tool()
def beep(hz: int = 1000, ms: int = 200, device: str = "speaker") -> str:
    """响一声。device 为 speaker(SP2 喇叭) 或 buzzer(SP1 蜂鸣器)。"""
    b = _connect()
    _audio(b, device).beep(hz, ms)
    return _ok({"hz": hz, "ms": ms, "device": device})


@server.tool()
def play_song(name: str, device: str = "speaker", semitones: int = 0, wait: bool = False) -> str:
    """播放内置旋律。name 可为曲名、英文别名或 RTTTL 文本；semitones 为移调半音数，wait 为阻塞等播完。"""
    b = _connect()
    rtttl = songs.lookup(name)
    secs = _audio(b, device).play(rtttl, wait=wait, semitones=semitones)
    return _ok({"song": name, "rtttl": rtttl, "device": device, "semitones": semitones,
                "seconds": round(secs, 1)})


@server.tool()
def motor_run(ms: int = 500) -> str:
    """振动马达运行指定毫秒（1–2000，到点自停）。"""
    _connect().motor.run(ms)
    return _ok({"ms": ms})


@server.tool()
def stop_all() -> str:
    """立即停止所有声音、马达，并熄灭 LED。"""
    _connect().stop_all()
    return _ok({"stopped": True})


# --------------------------------------------------------------------------- 输入
@server.tool()
def read_buttons() -> str:
    """读取当前按下的按键状态。"""
    return _ok(_connect().buttons.state())


@server.tool()
def buttons_wait(keys: str = "", timeout: float = 5.0, release: bool = False) -> str:
    """等待按键按下或松开。keys 为逗号分隔的键名（up/down/left/right/ok/an3），留空表示任意键。"""
    b = _connect()
    wanted = [k.strip() for k in keys.split(",") if k.strip()] or None
    name = b.buttons.wait_release(wanted, timeout) if release else b.buttons.wait(wanted, timeout)
    return _ok({"key": name, "pressed": name is not None, "release": release})


@server.tool()
def buttons_events() -> str:
    """读取自上次读取以来锁存的按键事件（press / release，不会漏掉很快的一下）。"""
    return _ok({"events": [{"key": k, "type": t} for k, t in _connect().buttons.events()]})


@server.tool()
def read_ir(timeout: float = 3.0) -> str:
    """采集红外接收头边沿并尝试 NEC 解码。timeout 为采集秒数，返回 frames（地址、命令、是否重复码）。"""
    b = _connect()
    frames = b.ir.capture(timeout)
    return _ok({"frames": [{"addr": a, "cmd": c, "repeat": r} for a, c, r in frames],
                "count": len(frames)})


# --------------------------------------------------------------------------- 时钟、存储、总线
@server.tool()
def rtc_now() -> str:
    """读取板载时钟（MCP79410，电池保持）。"""
    return _ok({"rtc": _connect().rtc.now().isoformat()})


@server.tool()
def rtc_set() -> str:
    """按电脑当前时间给板载时钟对时。"""
    return _ok({"rtc": _connect().rtc.set().isoformat()})


@server.tool()
def eeprom_read(addr: int, n: int = 16) -> str:
    """读取板载 EEPROM（24C128，16KB）指定地址起的 n 字节，返回十六进制字符串。"""
    return _ok({"addr": addr, "data_hex": _connect().eeprom.read(addr, n).hex()})


@server.tool()
def eeprom_write(addr: int, data_hex: str) -> str:
    """向板载 EEPROM 写入十六进制字节串（自动分页，掉电保持）。"""
    data = bytes.fromhex(data_hex)
    _connect().eeprom.write(addr, data)
    return _ok({"addr": addr, "bytes": len(data)})


@server.tool()
def i2c_scan() -> str:
    """扫描 I2C 总线，返回 7 位器件地址列表。"""
    return _ok({"devices": _connect().i2c_scan()})


@server.tool()
def i2c_transfer(addr: int, write_hex: str = "", read: int = 0) -> str:
    """任意 I2C 事务：先写 write_hex 字节，再读 read 字节，返回十六进制字符串。"""
    r = _connect().board.i2c_xfer(addr, bytes.fromhex(write_hex), read)
    return _ok({"addr": addr, "read_hex": r.hex()})


@server.tool()
def raw_command(line: str, timeout: float = 0.0) -> str:
    """直接发送一条固件命令（如 HELLO、I2CSCAN、BAUD 460800），返回 OK 后面的应答文本。"""
    r = _connect().board.command(line, timeout=timeout or None)
    return _ok({"command": line, "response": r})


@server.tool()
def list_songs() -> str:
    """列出所有内置旋律名称。"""
    return _ok({"songs": list(songs.SONGS)})


def main() -> None:
    """MCP stdio 入口。"""
    server.run("stdio")


if __name__ == "__main__":
    main()
