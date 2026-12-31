"""Offline protocol tests: fake evaluator (in-process) + raw WebSocket client.

No network, no model key, no third-party packages. The fake evaluator
answers harness requests synchronously through Session.handle_message,
which is exactly the id-pairing path the real evaluator uses.
"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import serve  # noqa: E402

TASK = {
    "type": "task", "protocol": 1, "session": "test-session",
    "instruction": (
        "Design a beam. Deflection must not exceed 12 mm.\n"
        "Stress shall remain within 250 MPa.\n"
        "Deliver report.md with calculations."),
    "workdir": "/app",
    "limits": {"agent_timeout_sec": 3600, "exec_timeout_sec": 600,
               "max_output_bytes": 100000, "max_write_bytes": 10000000},
    "mcp_servers": [],
}


class FakeEvaluator:
    """Records harness frames; auto-replies to requests by id."""

    def __init__(self, on_request=None):
        self.frames = []
        self.files = {}
        self.session = None
        self.on_request = on_request

    def send(self, frame):
        self.frames.append(frame)
        kind = frame.get("type")
        if kind not in ("exec", "read_file", "write_file", "http"):
            return
        if self.on_request and self.on_request(self, frame):
            return  # hook handled the reply (e.g. cancel path)
        if kind == "exec":
            result = {"ok": True, "exit_code": 0,
                      "output": "total 8\n-rw-r--r-- drawing.pdf\n",
                      "truncated": False, "timed_out": False}
        elif kind == "write_file":
            data = base64.b64decode(frame["content_b64"])
            if frame.get("append"):
                self.files[frame["path"]] = self.files.get(frame["path"], b"") + data
            else:
                self.files[frame["path"]] = data
            result = {"ok": True, "size": len(self.files[frame["path"]])}
        elif kind == "read_file":
            data = self.files.get(frame["path"], b"")
            result = {"ok": True, "content_b64": base64.b64encode(data).decode(),
                      "size": len(data), "truncated": False}
        else:  # http
            result = {"ok": True, "status": 200, "body_b64": ""}
        self.session.handle_message(
            {"type": "result", "id": frame["id"], **result})

    def types(self):
        return [f["type"] for f in self.frames]


def run_with_fake(model=None, on_request=None, task=None):
    fake = FakeEvaluator(on_request=on_request)
    session = serve.Session(task or TASK, fake.send)
    fake.session = session
    if model is None:
        with mock.patch.dict(os.environ, {}, clear=True):
            serve._solve_with_session(session, None)
    else:
        serve._solve_with_session(session, model)
    return fake, session


class TestProtocolCore(unittest.TestCase):
    def test_degraded_skeleton_flow(self):
        fake, _ = run_with_fake()
        types = fake.types()
        self.assertIn("exec", types)          # recon round-trip
        self.assertIn("write_file", types)
        self.assertEqual(types[-1], "done")
        done = fake.frames[-1]
        self.assertIn("skeleton", done["final_message"])
        body = fake.files["/app/report.md"].decode()
        self.assertIn("Deflection must not exceed 12 mm", body)
        self.assertIn("not** a completed", body)

    def test_request_ids_unique_and_paired(self):
        fake, _ = run_with_fake()
        ids = [f["id"] for f in fake.frames if "id" in f]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(0 < len(i) <= 128 for i in ids))

    def test_gate_extraction(self):
        gates = serve.extract_gates(TASK["instruction"])
        self.assertTrue(any("Deflection" in g for g in gates))
        self.assertTrue(any("250 MPa" in g for g in gates))
        self.assertEqual(serve.extract_deliverable_paths(TASK["instruction"]),
                         ["report.md"])

    def test_write_read_roundtrip_and_chunking(self):
        fake = FakeEvaluator()
        session = serve.Session(TASK, fake.send)
        fake.session = session
        payload = b"x" * (serve.WRITE_CHUNK_BYTES + 10)
        size = session.write_file("/app/big.bin", payload)
        self.assertEqual(size, len(payload))
        self.assertEqual(fake.files["/app/big.bin"], payload)
        self.assertEqual(session.read_file("/app/big.bin"), payload)
        writes = [f for f in fake.frames if f["type"] == "write_file"]
        self.assertEqual([w["append"] for w in writes], [False, True])

    def test_cancel_path_sends_done_promptly(self):
        def cancel_on_exec(fake, frame):
            if frame["type"] == "exec":
                fake.session.handle_message(
                    {"type": "cancel", "reason": "timeout"})
                return True  # no result reply; waiter must wake via cancel
            return False
        fake, _ = run_with_fake(on_request=cancel_on_exec)
        self.assertEqual(fake.types()[-1], "done")
        self.assertIn("Cancelled", fake.frames[-1]["final_message"])

    def test_model_repair_loop(self):
        calls = []

        class FakeModel:
            def complete(self, system, user):
                calls.append(user)
                if len(calls) == 1:
                    return "short TODO draft"
                return ("# Design\n\nDeflection checked: 9 mm within the "
                        "12 mm limit. Stress checked: 180 MPa within "
                        "250 MPa. Calculations and assumptions follow in "
                        "detail. " * 4)

        fake, _ = run_with_fake(model=FakeModel())
        self.assertEqual(len(calls), 2)       # produce + one repair
        self.assertEqual(fake.types()[-1], "done")
        self.assertIn("1 repair round", fake.frames[-1]["final_message"])
        self.assertNotIn("TODO", fake.files["/app/report.md"].decode())

    def test_http_rejects_non_mcp_url(self):
        task = dict(TASK, mcp_servers=[{"url": "http://mcp.local:9000/mcp"}])
        fake = FakeEvaluator()
        session = serve.Session(task, fake.send)
        fake.session = session
        with self.assertRaises(serve.TaskError):
            session.http("POST", "http://example.com/evil")
        session.http("POST", "http://mcp.local:9000/mcp", body=b"{}")

    def test_http_rejects_when_no_mcp_declared(self):
        fake = FakeEvaluator()
        session = serve.Session(TASK, fake.send)  # mcp_servers: []
        fake.session = session
        with self.assertRaises(serve.TaskError):
            session.http("POST", "http://example.com/evil")
        self.assertEqual(fake.frames, [])  # rejected locally, never sent

    def test_malformed_frames_and_bad_limits_do_not_crash(self):
        task = dict(TASK, limits={"agent_timeout_sec": "soon",
                                  "exec_timeout_sec": None},
                    mcp_servers="not-a-list")
        fake = FakeEvaluator()
        session = serve.Session(task, fake.send)
        fake.session = session
        self.assertEqual(session.agent_timeout_sec, 21600)
        self.assertEqual(session.mcp_urls, [])
        for junk in (["list"], "text", 42, None, {"type": "mystery"}):
            session.handle_message(junk)  # must not raise
        session.usage("m", -5, "x", None)  # clamped, never malformed
        usage = fake.frames[-1]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"],
                          usage["cache_read_tokens"]), (0, 0, 0))
        session.done("x" * 500000)  # truncated well under 16 MiB
        self.assertLessEqual(len(fake.frames[-1]["final_message"]), 200000)

    def test_no_model_env_means_no_client(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(serve.OpenAICompatibleClient.from_env())


# --- raw WebSocket client (masked client frames, per RFC 6455) -------------
def _client_frame(opcode, payload: bytes) -> bytes:
    mask = b"\x01\x02\x03\x04"
    header = bytearray([0x80 | opcode])
    if len(payload) < 126:
        header.append(0x80 | len(payload))
    elif len(payload) <= 0xFFFF:
        header.append(0x80 | 126)
        header += struct.pack(">H", len(payload))
    else:
        header.append(0x80 | 127)
        header += struct.pack(">Q", len(payload))
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return bytes(header) + mask + masked


def _read_server_frame(conn):
    b0, b1 = serve._recv_exact(conn, 2)
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack(">H", serve._recv_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", serve._recv_exact(conn, 8))[0]
    payload = serve._recv_exact(conn, length) if length else b""
    return b0 & 0x0F, payload


class TestWebSocketTransport(unittest.TestCase):
    def test_task_to_done_over_real_socket(self):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def serve_once():
            conn, _ = srv.accept()
            with conn, mock.patch.dict(os.environ, {}, clear=True):
                serve.handle_connection(conn)
            srv.close()

        thread = threading.Thread(target=serve_once, daemon=True)
        thread.start()

        key = base64.b64encode(b"0123456789abcdef").decode()
        with socket.create_connection(("127.0.0.1", port), timeout=10) as conn:
            conn.sendall((
                "GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n").encode())
            response = b""
            while b"\r\n\r\n" not in response:
                response += conn.recv(4096)
            expected = base64.b64encode(hashlib.sha1(
                (key + serve.WS_GUID).encode()).digest()).decode()
            self.assertIn(b"101", response.split(b"\r\n")[0])
            self.assertIn(expected.encode(), response)

            conn.sendall(_client_frame(0x1, json.dumps(TASK).encode()))
            seen = []
            for _ in range(50):
                opcode, payload = _read_server_frame(conn)
                if opcode != 0x1:
                    continue
                msg = json.loads(payload.decode())
                seen.append(msg["type"])
                if msg["type"] == "exec":
                    reply = {"type": "result", "id": msg["id"], "ok": True,
                             "exit_code": 0, "output": "drawing.pdf\n"}
                    conn.sendall(_client_frame(0x1, json.dumps(reply).encode()))
                elif msg["type"] == "write_file":
                    reply = {"type": "result", "id": msg["id"], "ok": True,
                             "size": 123}
                    conn.sendall(_client_frame(0x1, json.dumps(reply).encode()))
                elif msg["type"] == "done":
                    break
            self.assertIn("exec", seen)
            self.assertIn("write_file", seen)
            self.assertEqual(seen[-1], "done")
            conn.sendall(_client_frame(0x8, b""))
        thread.join(timeout=10)


if __name__ == "__main__":
    unittest.main()
