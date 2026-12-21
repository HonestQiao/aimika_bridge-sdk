"""演示①：自然语言操控 AI 米卡。

输入一句中文，解析意图后调用 SDK 门面动作（与 CLI/MCP 共用核心）。
示例：
    python3 examples/nl_control.py "把温湿度显示到屏幕上"
    python3 examples/nl_control.py "让 LED 亮一点"
    python3 examples/nl_control.py "播放小星星"
    python3 examples/nl_control.py "现在多少度"

解析用轻量关键词规则，目的是离线可复现地演示"自然语言 → 工具调用"闭环；
接真实 LLM 时，把 parse_intent() 换成模型输出同名 JSON 即可，执行层不动。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from aimika_bridge import Aimika_bridge, songs  # noqa: E402
from _common import parser, connect  # noqa: E402


def parse_intent(text: str) -> dict:
    """中文自然语言 → 意图 JSON（离线规则版；LLM 版输出同结构即可）。"""
    t = text.strip()
    if any(k in t for k in ("温湿度", "温度", "湿度", "多少度", "几度")):
        if any(k in t for k in ("显示", "屏幕", "OLED", "上屏")):
            return {"action": "show_temp_humidity"}
        return {"action": "read_temp_humidity"}
    if any(k in t for k in ("播放", "放首", "来首", "音乐", "旋律")):
        for name in songs.SONGS:
            if name in t:
                return {"action": "play_song", "song": name}
        alias = {"星星": "小星星", "老虎": "两只老虎", "欢乐颂": "欢乐颂", "生日": "生日歌"}
        for key, val in alias.items():
            if key in t:
                return {"action": "play_song", "song": val}
        return {"action": "play_song", "song": "小星星"}
    if "LED" in t.upper() or "灯" in t:
        if any(k in t for k in ("灭", "关", "熄")):
            return {"action": "led", "brightness": 1023}
        if any(k in t for k in ("亮", "开")):
            return {"action": "led", "brightness": 0}
        return {"action": "led", "brightness": 300}
    if any(k in t for k in ("清屏", "清空", "擦掉")):
        return {"action": "oled_clear"}
    if any(k in t for k in ("显示", "写", "文字")) and not any(k in t for k in ("温度", "湿度")):
        # 取引号里的文字，没有就用整句去掉常见动词
        for q in ("'", '"', "“", "”", "「", "」"):
            if q in t:
                parts = [p for p in t.split(q) if p.strip()]
                if parts:
                    return {"action": "oled_text", "text": parts[len(parts) // 2].strip()}
        text = t
        for verb in ("显示", "写下", "写", "文字"):
            if text.startswith(verb):
                text = text[len(verb):].strip()
                break
        return {"action": "oled_text", "text": text or t}
    return {"action": "unknown"}


def execute(b: Aimika_bridge, intent: dict) -> dict:
    """意图 JSON → SDK 动作。"""
    act = intent["action"]
    if act == "show_temp_humidity":
        t, h = b.sht40.read()
        b.oled.clear().text(f"Temp: {t:.1f} C", 0, 8, 16).text(f"Humi: {h:.0f} %", 0, 36, 16).show()
        return {"temp_c": t, "humidity": h, "shown": True}
    if act == "read_temp_humidity":
        return {"temp_c": b.temperature(), "humidity": b.humidity()}
    if act == "play_song":
        secs = b.speaker.play(intent["song"], wait=False)
        return {"song": intent["song"], "seconds": round(secs, 1)}
    if act == "led":
        b.led.raw(intent["brightness"])
        return {"brightness": intent["brightness"]}
    if act == "oled_clear":
        b.oled.clear().show()
        return {"cleared": True}
    if act == "oled_text":
        b.oled.clear().text(intent["text"], 0, 24, 16).show()
        return {"text": intent["text"]}
    return {"error": f"不认识的意图：{act}"}


def main() -> int:
    p = parser("自然语言操控 AI 米卡")
    p.add_argument("text", nargs="*", help="要说的话，如：把温湿度显示到屏幕上")
    args = p.parse_args()
    text = " ".join(args.text) or "把温湿度显示到屏幕上"

    intent = parse_intent(text)
    print(f"你说：{text}")
    print(f"意图：{json.dumps(intent, ensure_ascii=False)}")

    b = connect(args)
    try:
        result = execute(b, intent)
        print(f"执行：{json.dumps(result, ensure_ascii=False, default=str)}")
    finally:
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
