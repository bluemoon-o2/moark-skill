"""Offline sanity tests for jlab.py (no server needed)."""
import os
import sys
import unittest
import unittest.mock

os.environ.setdefault("JLAB_URL", "http://host:1234/vm-abc")
os.environ.setdefault("JLAB_TOKEN", "t" * 48)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import jlab  # noqa: E402


class FakeSock:
    def __init__(self):
        self.sent = b""

    def sendall(self, data):
        self.sent += data

    def recv(self, n):
        return b""


class TestURL(unittest.TestCase):
    def test_ws_url(self):
        self.assertTrue(jlab.ws_url("/api/kernels/k/channels").startswith("ws://host:1234/vm-abc/api/kernels/k/channels"))

    def test_config_rejects_lab_suffix(self):
        with unittest.mock.patch.object(jlab, "BASE", "http://host/vm-abc/lab"):
            with self.assertRaises(SystemExit) as cm:
                jlab.ensure_config()
            self.assertEqual(cm.exception.code, 1)


class TestWebSocketFrames(unittest.TestCase):
    def test_client_frame_is_masked(self):
        w = object.__new__(jlab.WS)
        w.sock, w._buf = FakeSock(), b""
        w._send_frame(1, b"hello")
        raw = w.sock.sent
        self.assertEqual(raw[0] & 0x0F, 1)
        self.assertTrue(raw[1] & 0x80)

    def test_server_frame_decode(self):
        w = object.__new__(jlab.WS)
        w.sock, w._buf = FakeSock(), bytes([0x81, 5]) + b"world"
        self.assertEqual(w._recv_frame(), (0x80, 1, b"world"))

    def test_ping_does_not_break_recv_text(self):
        w = object.__new__(jlab.WS)
        w.sock = FakeSock()
        w._buf = bytes([0x89, 0]) + bytes([0x81, 2]) + b"ok"
        self.assertEqual(w.recv_text(), "ok")
        self.assertEqual(w.sock.sent[0] & 0x0F, 10)


if __name__ == "__main__":
    unittest.main()
