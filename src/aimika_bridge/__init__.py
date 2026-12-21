"""aimika_bridge —— 威芯米 AI 米卡 Python SDK。

    from aimika_bridge import Aimika_bridge
    with Aimika_bridge() as b:                       # 自动找板子、握手
        b.oled.text("你好，米卡").show()
    with Aimika_bridge(simulate=True) as b:          # 没有板子也能跑
        b.oled.text("你好").show()
"""

from . import firmware, songs
from .client import DEFAULT, Aimika_bridge
from .playback import play_frames
from .errors import (Aimika_bridgeCommandError, Aimika_bridgeConnectError, Aimika_bridgeError, Aimika_bridgeFirmwareError, Aimika_bridgePortBusy,
                     Aimika_bridgeProtocolError, Aimika_bridgeTimeout)
from .sim import LoopbackLink, VirtualFirmware
from .transport import BAUDS, DEFAULT_BAUD, PID, VID, PortInfo, discover_ports

__version__ = "1.0.0"
__all__ = ["Aimika_bridge", "play_frames", "songs", "Aimika_bridgeError", "Aimika_bridgeConnectError", "Aimika_bridgePortBusy", "Aimika_bridgeTimeout",
           "Aimika_bridgeProtocolError", "Aimika_bridgeFirmwareError", "Aimika_bridgeCommandError", "VirtualFirmware",
           "LoopbackLink", "PortInfo", "discover_ports", "BAUDS", "DEFAULT_BAUD", "VID", "PID", "DEFAULT",
           "__version__"]

#: 随包固件文件的信息：{"path", "bytes", "md5", "fw", "proto"}；这个包没带固件时是 None
firmware_hex = firmware.hex_info()
