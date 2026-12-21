"""aimika_bridge MCP 服务器 —— 把 AI 米卡的能力暴露成 MCP 工具。

设计：所有工具都是对 SDK 门面 `Aimika_bridge` 的薄封装，与 CLI/Skill 共用同一套核心，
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
import sys
from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer

from . import songs
from .client import Aimika_bridge

# 连接由 lifespan 建立、所有工具共用；避免每次调用都重新握手（串口只能独占一个客户端）
_board: Aimika_bridge | None = None
_error: str | None = None


def _connect() -> Aimika_bridge:
    if _board is None:
        raise RuntimeError(f"板子未连接：{_error or 'MCP 服务器未完成初始化'}")
    return _board


def _ok(data: dict) -> str:
    """统一返回 JSON 文本，便于智能体解析。"""
    return json.dumps(data, ensure_ascii=False, default=str)


@asynccontextmanager
async def _lifespan(server: MCPServer):
    global _board, _error
    simulate = os.environ.get("AIMIKA_BRIDGE_SIM", "").lower() in ("1", "true", "yes")
    try:
        _board = Aimika_bridge(simulate=simulate).connect()
        _error = None
    except Exception as exc:  # 连不上也让服务器起来，工具调用时给出清晰错误
        _board = None
        _error = f"{type(exc).__name__}: {exc}"
    try:
        yield _board
    finally:
        if _board is not None:
            try:
                _board.close()
            except Exception:
                pass


server = MCPServer(
    name="aimika_bridge",
    instructions="威芯米 AI 米卡开发板的控制工具。读传感器、显示文字到 OLED、LED、蜂鸣、播放旋律、读按键、红外解码。",
    lifespan=_lifespan,
)


@server.tool()
def board_info() -> str:
    """板子信息：固件版本、协议、运行时间、器件地址、复位原因。"""
    b = _connect()
    return _ok({"fw": b.info.get("fw"), "proto": b.info.get("proto"),
                "uptime_ms": b.uptime_ms, "devices": b.info.get("dev"),
                "reset": b.reset_info(), "port": b.port, "simulate": b._simulate})


@server.tool()
def read_sensors() -> str:
    """读取全部传感器：温湿度(SHT40)、板温、加速度、陀螺、电源电压、RTC、ADC。"""
    return _ok(_connect().sensors())


@server.tool()
def temperature_humidity() -> str:
    """读取 SHT40 的温度(°C)与相对湿度(%RH)，比 read_sensors 更快。"""
    b = _connect()
    return _ok({"temp_c": b.temperature(), "humidity": b.humidity()})


@server.tool()
def oled_text(text: str, x: int = 0, y: int = 0, size: int = 16) -> str:
    """在 OLED 上显示一行文字（覆盖当前画面并立即刷新）。x/y 为像素坐标，size 为字高。"""
    b = _connect()
    b.oled.text(text, x=x, y=y, size=size).show()
    return _ok({"shown": text, "x": x, "y": y, "size": size})


@server.tool()
def oled_clear() -> str:
    """清空 OLED 屏幕。"""
    _connect().oled.clear().show()
    return _ok({"cleared": True})


@server.tool()
def show_temperature_humidity() -> str:
    """一键把温湿度读到 OLED 显示（两行：温度、湿度），返回读数。这是 Skill 演示的核心动作。"""
    b = _connect()
    t, h = b.sht40.read()
    b.oled.clear().text(f"Temp: {t:.1f} C", 0, 8, 16).text(f"Humi: {h:.0f} %", 0, 36, 16).show()
    return _ok({"temp_c": t, "humidity": h, "shown_on_oled": True})


@server.tool()
def set_led(brightness: int) -> str:
    """设置板载 LED1 亮度（固件原始值），0=最亮，1023=熄灭。"""
    b = _connect()
    b.led.raw(brightness)
    return _ok({"brightness": brightness})


@server.tool()
def beep(hz: int = 1000, ms: int = 200, device: str = "speaker") -> str:
    """响一声。device 为 speaker(SP2 喇叭) 或 buzzer(SP1 蜂鸣器)。"""
    b = _connect()
    audio = b.buzzer if device == "buzzer" else b.speaker
    audio.beep(hz, ms)
    return _ok({"hz": hz, "ms": ms, "device": device})


@server.tool()
def play_song(name: str, device: str = "speaker") -> str:
    """播放内置旋律。name 可选：小星星/twinkle、两只老虎/frere、欢乐颂/ode、生日歌/birthday。非阻塞。"""
    b = _connect()
    key = songs.lookup(name)
    audio = b.buzzer if device == "buzzer" else b.speaker
    secs = audio.play(key, wait=False)
    return _ok({"song": key, "device": device, "seconds": round(secs, 1)})


@server.tool()
def stop_all() -> str:
    """立即停止所有声音、马达，并熄灭 LED。"""
    _connect().stop_all()
    return _ok({"stopped": True})


@server.tool()
def read_buttons() -> str:
    """读取当前按下的按键状态。"""
    return _ok(_connect().buttons.state())


@server.tool()
def read_ir() -> str:
    """读取红外接收头捕获到的边沿并尝试 NEC 解码（需先由 ir_capture 采集）。返回最近一次解码。"""
    b = _connect()
    return _ok({"note": "红外实收请用 ir_live_assistant.py 交互脚本；此工具保留为状态查询",
                "ir_initialized": b.ir is not None})


@server.tool()
def list_songs() -> str:
    """列出所有内置旋律名称。"""
    return _ok({"songs": list(songs.SONGS)})


def main() -> None:
    """MCP stdio 入口。"""
    server.run("stdio")


if __name__ == "__main__":
    main()
