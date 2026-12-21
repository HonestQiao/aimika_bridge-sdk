"""SDK 的异常类型。调用方只认 Aimika_bridgeError 这个基类就够了。"""

from __future__ import annotations


class Aimika_bridgeError(Exception):
    """所有 aimika_bridge 异常的基类。"""


class Aimika_bridgeConnectError(Aimika_bridgeError):
    """找不到板子、串口打不开，或者握手失败。"""


class Aimika_bridgePortBusy(Aimika_bridgeConnectError):
    """串口正被别的程序占用（同一时刻只能有一个程序连板子）。"""


class Aimika_bridgeTimeout(Aimika_bridgeError):
    """命令发出后，板子没有在规定时间内应答。"""


class Aimika_bridgeProtocolError(Aimika_bridgeError):
    """板子的应答格式与协议不符。"""


class Aimika_bridgeFirmwareError(Aimika_bridgeError):
    """板上的固件版本与 SDK 要求的不匹配。"""


ERR_MEANING = {
    1: "未知命令（固件可能需要升级）",
    2: "参数不对",
    3: "器件或总线出错",
    4: "校验不符",
    5: "载荷超时（数据没传完）",
    6: "OLED 写入失败",
    7: "串口收发出错，已重新同步",
    9: "蜂鸣器正在响，无法测量扬声器",
}


class Aimika_bridgeCommandError(Aimika_bridgeError):
    """固件对命令回了 ERR。code 是固件的错误码，message 是固件的说明。"""

    def __init__(self, code: int, message: str = "", command: str = ""):
        self.code = code
        self.message = message
        self.command = command
        text = f"ERR {code}" + (f" {message}" if message else "")
        super().__init__(f"固件拒绝了命令 {command.strip()!r}：{text}")

    @property
    def meaning(self) -> str:
        return ERR_MEANING.get(self.code, "")
