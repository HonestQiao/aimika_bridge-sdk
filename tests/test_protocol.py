import unittest

import helpers  # noqa: F401
from aimika_bridge.errors import Aimika_bridgeCommandError, Aimika_bridgeTimeout
from aimika_bridge.protocol import Protocol


class FakeLink:
    """照脚本应答的假串口。handler(收到的字节) → 要吐回的字节；不给 handler 就一律不应答。"""

    def __init__(self, handler=None):
        self.handler = handler
        self.written: list[bytes] = []
        self.rx = bytearray()
        self.baud = 115200
        self.is_open = True

    def write(self, data):
        self.written.append(bytes(data))
        if self.handler:
            self.rx += self.handler(bytes(data))

    def read_line(self, timeout):
        i = self.rx.find(b"\n")
        if i < 0:
            return None
        line = bytes(self.rx[:i + 1])
        del self.rx[:i + 1]
        return line

    def read(self, n, timeout):
        data = bytes(self.rx[:n])
        del self.rx[:n]
        return data

    def reset_input(self):
        self.rx.clear()


def echo_firmware(extra):
    """会答 ECHO 口令的假固件；其他命令按 extra 里的脚本（列表，逐条取；None = 不应答）。"""
    queue = list(extra)

    def handler(data):
        if data.startswith(b"\nECHO "):
            nonce = data.strip().split()[-1].decode()
            return f"OK {nonce}\r\n".encode()
        item = queue.pop(0) if queue else b""
        return item or b""

    return handler


class TestProtocol(unittest.TestCase):
    def test_ok(self):
        link = FakeLink(echo_firmware([b"OK PONG 123\r\n"]))
        p = Protocol(link, timeout=0.2)
        self.assertEqual(p.command("PING"), "PONG 123")
        self.assertEqual(link.written[-1], b"PING\n")
        self.assertEqual(p.stats["commands"], 1)

    def test_empty_ok(self):
        link = FakeLink(echo_firmware([b"OK\r\n", b"OK\r\n"]))
        p = Protocol(link, timeout=0.2)
        self.assertEqual(p.command("LED 0"), "")

    def test_err(self):
        link = FakeLink(echo_firmware([b"ERR 2 bad arg\r\n"]))
        p = Protocol(link, timeout=0.2)
        with self.assertRaises(Aimika_bridgeCommandError) as cm:
            p.command("LED 5000")
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(cm.exception.message, "bad arg")
        self.assertIn("LED 5000", str(cm.exception))

    def test_stale_lines_skipped(self):
        link = FakeLink(echo_firmware([b"\r\nHB 123\r\ngarbage\r\nOK yes\r\n"]))
        p = Protocol(link, timeout=0.2)
        self.assertEqual(p.command("ECHO yes"), "yes")
        self.assertEqual(p.stats["stale"], 1)

    def test_garbage_response(self):
        link = FakeLink(echo_firmware([b"WHAT\r\nOK\r\n"]))
        p = Protocol(link, timeout=0.2)
        self.assertEqual(p.command("LED 1"), "")      # 来路不明的行跳过，继续等 OK

    def test_bad_line_text(self):
        p = Protocol(FakeLink(echo_firmware([])), timeout=0.2)
        for bad in ("", "A\nB", "A\r", "x" * 96, "LED é"):
            with self.assertRaises(ValueError):
                p.command(bad)

    def test_payload_appended(self):
        link = FakeLink(echo_firmware([b"OK\r\n"]))
        p = Protocol(link, timeout=0.2)
        p.command("SRAMW 0 *3", payload=b"abc")
        self.assertEqual(link.written[-1], b"SRAMW 0 *3\nabc")

    def test_timeout_then_resync_and_retry(self):
        # 第一次命令没有应答；ECHO 口令对上了；重发一次得到 OK
        link = FakeLink(echo_firmware([None, b"OK\r\n"]))
        p = Protocol(link, timeout=0.1)
        self.assertEqual(p.command("LED 1"), "")
        self.assertEqual(p.stats["retries"], 1)
        self.assertEqual(p.stats["timeouts"], 1)
        self.assertEqual([w[:4] for w in link.written], [b"\nECH", b"LED ", b"\nECH", b"LED "])   # 对齐、命令、再对齐、重发

    def test_timeout_dead_board(self):
        link = FakeLink(echo_firmware([]))
        p = Protocol(link, timeout=0.05)
        with self.assertRaises(Aimika_bridgeTimeout):
            p.command("PING")

    def test_no_retry_for_baud(self):
        link = FakeLink(echo_firmware([None, b"OK\r\n"]))
        p = Protocol(link, timeout=0.05)
        with self.assertRaises(Aimika_bridgeTimeout):
            p.command("BAUD 460800")
        self.assertEqual(p.stats["retries"], 0)

    def test_sync_discards_late_replies(self):
        # 上一个命令迟到的应答夹在对齐口令前面回来：对齐时要把它丢掉，不能当成本次命令的应答
        state = {"first": True}

        def handler(data):
            if data.startswith(b"\nECHO "):
                nonce = data.strip().split()[-1].decode()
                late = b"OK late\r\n" if state.pop("first", False) else b""
                return late + f"OK {nonce}\r\n".encode()
            return b"OK\r\n"

        p = Protocol(FakeLink(handler), timeout=0.1)
        self.assertEqual(p.command("LED 2"), "")

    def test_binary(self):
        link = FakeLink(lambda data: bytes(range(5)) if data.startswith(b"DUMP") else b"")
        p = Protocol(link, timeout=0.2)
        p._synced = True
        self.assertEqual(p.binary("DUMP 5", 5), bytes(range(5)))

    def test_binary_short(self):
        link = FakeLink(lambda data: b"\x00\x01" if data.startswith(b"SRAMR") else b"")
        p = Protocol(link, timeout=0.05)
        p._synced = True
        with self.assertRaises(Aimika_bridgeTimeout):
            p.binary("SRAMR 0 4", 4)

    def test_ok_ish_is_not_a_response(self):
        link = FakeLink(echo_firmware([b"OKISH\r\nOK\r\n"]))
        p = Protocol(link, timeout=0.1)
        self.assertEqual(p.command("X"), "")      # "OKISH" 不算应答，跳过等真正的 OK
        self.assertEqual(p.stats["stale"], 1)


if __name__ == "__main__":
    unittest.main()
