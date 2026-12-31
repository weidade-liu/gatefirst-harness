"""GateFirst harness entry point: original WebSocket protocol v1 implementation.

Written from the protocol summary in docs/kit-notes-20261225.md (itself a
digest of the public kit docs). No kit/sample code is used: transport is a
small RFC 6455 server built on the standard library, so the harness runs
with zero third-party dependencies and the protocol core is unit-testable
offline with a fake evaluator.

Protocol shape (v1):
  evaluator -> harness : first frame {"type":"task", ...}; later
                         {"type":"result","id":...} replies and
                         {"type":"cancel","reason":...}
  harness -> evaluator : requests exec/read_file/write_file/http, each with
                         a unique id, <=8 in flight, one result reply each;
                         one-way log/usage/done/error frames.
  Every frame is one UTF-8 JSON object, <=16 MiB.

Solve loop (GateFirst): extract hard gates from the instruction -> plan ->
produce deliverable -> verify against the gate list -> repair (<=2 rounds,
time-budget aware). The model layer is pluggable via MODEL_BASE_URL /
MODEL_API_KEY / MODEL_NAME (OpenAI-compatible chat completions over
urllib). With no model configured the harness degrades to a deterministic
skeleton (gate list + deliverable draft + explanatory done) instead of
crashing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
import uuid

MAX_FRAME_BYTES = 16 * 1024 * 1024          # protocol frame ceiling
MAX_IN_FLIGHT = 8                            # protocol concurrency ceiling
WRITE_CHUNK_BYTES = 6 * 1024 * 1024          # raw bytes per write_file call
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class Cancelled(Exception):
    """Evaluator cancelled (timeout); finish with done as fast as possible."""


class TaskError(Exception):
    """A request to the evaluator failed (ok:false / malformed / closed)."""


# --------------------------------------------------------------------------
# Protocol core (transport-agnostic; `send` takes one dict per frame)
# --------------------------------------------------------------------------
class Session:
    def __init__(self, task: dict, send):
        self.task = task
        self._send = send
        self._send_lock = threading.Lock()
        self._pending: dict[str, dict] = {}
        self._pending_lock = threading.Lock()
        self._inflight = threading.Semaphore(MAX_IN_FLIGHT)
        self.cancelled = threading.Event()
        self.cancel_reason = ""
        self._done_sent = False
        limits = task.get("limits") if isinstance(task.get("limits"), dict) else {}

        def _num(value, default):
            try:
                out = float(value)
            except (TypeError, ValueError):
                return default
            return out if out > 0 else default

        self.agent_timeout_sec = _num(limits.get("agent_timeout_sec"), 21600)
        self.exec_timeout_sec = _num(limits.get("exec_timeout_sec"), 600)
        self.workdir = str(task.get("workdir") or "/app")
        self.instruction = str(task.get("instruction") or "")
        servers = task.get("mcp_servers")
        self.mcp_urls = [s.get("url") for s in servers
                         if isinstance(s, dict) and s.get("url")] \
            if isinstance(servers, list) else []
        self._t0 = time.monotonic()

    # -- time -------------------------------------------------------------
    def time_left(self) -> float:
        return max(0.0, self.agent_timeout_sec - (time.monotonic() - self._t0))

    # -- incoming frames (called by the transport reader) ------------------
    def handle_message(self, msg: dict) -> None:
        if not isinstance(msg, dict):
            return  # malformed frame; never let it kill the reader
        kind = msg.get("type")
        if kind == "result":
            rid = msg.get("id")
            with self._pending_lock:
                slot = self._pending.get(rid)
            if slot is not None:
                slot["result"] = msg
                slot["event"].set()
        elif kind == "cancel":
            self.cancel_reason = str(msg.get("reason") or "cancelled")
            self.cancelled.set()
            # Wake every waiter so the solve loop can send done promptly.
            with self._pending_lock:
                slots = list(self._pending.values())
            for slot in slots:
                slot["event"].set()

    # -- outgoing frames ----------------------------------------------------
    def _emit(self, frame: dict) -> None:
        raw = json.dumps(frame, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_FRAME_BYTES:
            raise TaskError(f"outgoing frame {len(raw)} bytes exceeds 16 MiB")
        with self._send_lock:
            self._send(frame)

    def log(self, text: str) -> None:
        try:
            self._emit({"type": "log", "text": str(text)[:8000]})
        except Exception:
            pass  # logging must never kill the solve loop

    def usage(self, model: str, input_tokens: int, output_tokens: int,
              cache_read_tokens: int = 0) -> None:
        def _count(value):
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                return 0
        self._emit({"type": "usage", "model": str(model),
                    "input_tokens": _count(input_tokens),
                    "output_tokens": _count(output_tokens),
                    "cache_read_tokens": _count(cache_read_tokens)})

    def done(self, final_message: str) -> None:
        if self._done_sent:
            return
        self._done_sent = True
        # Truncate so the frame can never breach the 16 MiB ceiling.
        self._emit({"type": "done",
                    "final_message": str(final_message)[:200000]})

    def error(self, message: str) -> None:
        if self._done_sent:
            return
        self._done_sent = True
        self._emit({"type": "error", "message": str(message)[:200000]})

    # -- request/response ---------------------------------------------------
    def request(self, kind: str, timeout: float | None = None, **fields) -> dict:
        if self.cancelled.is_set():
            raise Cancelled(self.cancel_reason or "cancelled")
        if not self._inflight.acquire(timeout=max(1.0, self.time_left())):
            raise TaskError("could not acquire in-flight slot")
        rid = uuid.uuid4().hex[:32]
        slot = {"event": threading.Event(), "result": None}
        with self._pending_lock:
            self._pending[rid] = slot
        try:
            self._emit({"type": kind, "id": rid, **fields})
            wait = timeout if timeout is not None else max(30.0, self.time_left())
            if not slot["event"].wait(timeout=wait):
                raise TaskError(f"{kind} request timed out waiting for result")
            if self.cancelled.is_set() and slot["result"] is None:
                raise Cancelled(self.cancel_reason or "cancelled")
            result = slot["result"] or {}
            if result.get("ok") is False:
                raise TaskError(f"{kind} failed: {result.get('error') or result}")
            return result
        finally:
            with self._pending_lock:
                self._pending.pop(rid, None)
            self._inflight.release()

    def exec(self, command: str, timeout_sec: int = 120) -> dict:
        timeout_sec = int(max(1, min(timeout_sec, self.exec_timeout_sec)))
        return self.request("exec", timeout=timeout_sec + 60,
                            command=command, timeout_sec=timeout_sec)

    def read_file(self, path: str) -> bytes:
        result = self.request("read_file", path=path)
        try:
            return base64.b64decode(result.get("content_b64") or "",
                                    validate=True)
        except (ValueError, TypeError) as exc:
            raise TaskError(f"read_file returned invalid base64: {exc}") \
                from exc

    def write_file(self, path: str, content: bytes) -> int:
        """Chunked write: first chunk truncates, later chunks append."""
        total = 0
        chunks = [content[i:i + WRITE_CHUNK_BYTES]
                  for i in range(0, len(content), WRITE_CHUNK_BYTES)] or [b""]
        for i, chunk in enumerate(chunks):
            result = self.request(
                "write_file", path=path,
                content_b64=base64.b64encode(chunk).decode("ascii"),
                append=i > 0)
            total = int(result.get("size") or (total + len(chunk)))
        return total

    def http(self, method: str, url: str, headers: dict | None = None,
             body: bytes = b"", timeout_sec: int = 60) -> dict:
        # http is only ever allowed to the task's declared MCP URLs;
        # with none declared, every http request is rejected locally
        # instead of earning a malformed-frame strike from the evaluator.
        if not any(url.startswith(u) for u in self.mcp_urls):
            raise TaskError(f"http URL is not a declared MCP server: {url}")
        return self.request(
            "http", timeout=timeout_sec + 30, method=method, url=url,
            headers=headers or {},
            body_b64=base64.b64encode(body).decode("ascii"),
            timeout_sec=int(timeout_sec))


# --------------------------------------------------------------------------
# Model layer (pluggable; stdlib urllib, OpenAI-compatible chat completions)
# --------------------------------------------------------------------------
class OpenAICompatibleClient:
    def __init__(self, base_url: str, api_key: str, model: str,
                 on_usage=None, timeout_sec: float = 1800):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.on_usage = on_usage
        self.timeout_sec = timeout_sec

    @classmethod
    def from_env(cls, on_usage=None):
        base = os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
        key = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY")
        name = os.environ.get("MODEL_NAME") or os.environ.get("MODEL_API")
        if not (base and key and name):
            return None
        return cls(base, key, name, on_usage=on_usage)

    def complete(self, system: str, user: str) -> str:
        url = self.base_url + "/chat/completions"
        payload = {"model": self.model, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user}]}
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise TaskError(f"model call failed: {exc}") from exc
        if not isinstance(data, dict):
            raise TaskError("model returned a non-object response")
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        details = usage.get("prompt_tokens_details")
        if self.on_usage:
            self.on_usage(self.model,
                          usage.get("prompt_tokens") or 0,
                          usage.get("completion_tokens") or 0,
                          (details.get("cached_tokens") or 0)
                          if isinstance(details, dict) else 0)
        choices = data.get("choices") or []
        if not choices:
            raise TaskError("model returned no choices")
        return (choices[0].get("message") or {}).get("content") or ""


# --------------------------------------------------------------------------
# GateFirst solve loop
# --------------------------------------------------------------------------
_GATE_HINTS = re.compile(
    r"(must|shall|required|requirement|at least|at most|not exceed|no more|"
    r"no less|minimum|maximum|limit|≤|≥|<=|>=|within|exactly|deadline|"
    r"deliver|submit|include)", re.IGNORECASE)
_PATH_HINT = re.compile(r"[\w./-]+\.(?:md|txt|csv|json|docx|xlsx|pdf|py)\b")


def extract_gates(instruction: str) -> list[str]:
    """Deterministic hard-gate extraction: constraint-bearing lines, deduped."""
    gates: list[str] = []
    for raw in re.split(r"[\n;•·]+", instruction or ""):
        line = raw.strip(" \t-*\r")
        if len(line) < 8 or len(line) > 400:
            continue
        if _GATE_HINTS.search(line) and line not in gates:
            gates.append(line)
    return gates[:60]


def extract_deliverable_paths(instruction: str) -> list[str]:
    paths = []
    for match in _PATH_HINT.findall(instruction or ""):
        if match not in paths and not match.startswith("http"):
            paths.append(match)
    return paths[:10]


def _verify_deliverable(text: str, gates: list[str]) -> list[str]:
    """Cheap deterministic checks; returns repair instructions (empty=pass)."""
    issues = []
    if len(text.strip()) < 200:
        issues.append("deliverable is under 200 characters; expand it")
    lowered = text.lower()
    for gate in gates:
        keywords = [w for w in re.findall(r"[a-z]{5,}", gate.lower())
                    if w not in ("must", "shall", "required", "include",
                                 "deliver", "submit", "within", "exactly")]
        if keywords and not any(k in lowered for k in keywords[:4]):
            issues.append(f"gate not visibly addressed: {gate[:120]}")
    if "todo" in lowered or "tbd" in lowered:
        issues.append("deliverable still contains TODO/TBD placeholders")
    return issues[:12]


_SYSTEM = ("You are a careful physical-engineering agent. Hard constraints "
           "are gates: every one must pass before optimising anything. "
           "Show calculations, state assumptions, and address each listed "
           "gate explicitly by name.")


def solve(session: Session, model=None) -> str:
    """Run GateFirst; always ends by sending done (or raising Cancelled)."""
    gates = extract_gates(session.instruction)
    paths = extract_deliverable_paths(session.instruction)
    deliverable = next((p for p in paths if p.endswith((".md", ".txt"))),
                       "deliverable.md")
    if not deliverable.startswith("/"):
        deliverable = f"{session.workdir.rstrip('/')}/{deliverable}"
    session.log(f"GateFirst: {len(gates)} hard gates extracted; "
                f"deliverable -> {deliverable}")
    for gate in gates:
        session.log(f"gate: {gate}")

    # Recon: what files did the task ship? (also proves exec round-trip)
    listing = ""
    try:
        result = session.exec(f"ls -la {session.workdir} 2>/dev/null | head -100",
                              timeout_sec=60)
        listing = str(result.get("output") or "")[:4000]
    except TaskError as exc:
        session.log(f"recon exec failed (continuing): {exc}")

    reserve = min(120.0, max(10.0, session.agent_timeout_sec * 0.05))
    if model is None:
        body = _skeleton(session, gates, listing)
        session.write_file(deliverable, body.encode("utf-8"))
        summary = (f"Deliverable draft written to {deliverable}. "
                   f"{len(gates)} hard gates extracted and listed. "
                   "No model was configured (MODEL_BASE_URL/MODEL_API_KEY/"
                   "MODEL_NAME unset), so this is a deterministic skeleton, "
                   "not a completed engineering design.")
        session.done(summary)
        return summary

    gate_block = "\n".join(f"- {g}" for g in gates) or "- (none extracted)"
    draft = model.complete(_SYSTEM, (
        f"Task instruction:\n{session.instruction}\n\n"
        f"Hard gates (all must pass):\n{gate_block}\n\n"
        f"Workdir listing:\n{listing}\n\n"
        "Produce the complete deliverable document in Markdown. Address "
        "every gate explicitly, include calculations and assumptions, and "
        "end with a gate-by-gate compliance table."))
    repairs = 0
    while True:
        if session.cancelled.is_set():
            raise Cancelled(session.cancel_reason or "cancelled")
        issues = _verify_deliverable(draft, gates)
        session.log(f"verify: {len(issues)} issue(s), repair round {repairs}")
        if not issues or repairs >= 2 or session.time_left() <= reserve:
            break
        repairs += 1
        draft = model.complete(_SYSTEM, (
            "Revise the deliverable below. Fix exactly these verifier "
            "issues without dropping anything that already passes:\n"
            + "\n".join(f"- {i}" for i in issues)
            + f"\n\nHard gates:\n{gate_block}\n\nDeliverable:\n{draft}"))
    session.write_file(deliverable, draft.encode("utf-8"))
    remaining = _verify_deliverable(draft, gates)
    summary = (f"Deliverable written to {deliverable} after {repairs} "
               f"repair round(s). {len(gates)} hard gates tracked; "
               f"deterministic verifier issues remaining: {len(remaining)}"
               + (": " + "; ".join(remaining[:3]) if remaining else "."))
    session.done(summary)
    return summary


def _skeleton(session: Session, gates: list[str], listing: str) -> str:
    gate_lines = "\n".join(f"- [ ] {g}" for g in gates) or "- [ ] (none extracted)"
    return (
        "# Deliverable (GateFirst skeleton — no model configured)\n\n"
        "This draft was produced by the deterministic fallback path because "
        "no model endpoint was configured. It records the extracted hard "
        "gates and task context so the run is auditable; it is **not** a "
        "completed engineering design.\n\n"
        f"## Hard gates\n\n{gate_lines}\n\n"
        f"## Task instruction\n\n{session.instruction}\n\n"
        f"## Workdir listing\n\n```\n{listing}\n```\n")


def run_session(task: dict, send, model=None) -> None:
    """Drive one task to done/error; never raises to the transport."""
    session = Session(task, send)
    if model is None:
        model = OpenAICompatibleClient.from_env(on_usage=session.usage)
    try:
        solve(session, model=model)
    except Cancelled:
        try:
            session.done("Cancelled by evaluator before completion; any "
                         "deliverables already written remain in the workdir.")
        except Exception:
            pass
    except Exception as exc:  # deliverables so far are still graded
        try:
            session.error(f"harness error: {exc}")
        except Exception:
            pass


# --------------------------------------------------------------------------
# Minimal RFC 6455 WebSocket server (stdlib only)
# --------------------------------------------------------------------------
def _ws_accept_key(key: str) -> str:
    digest = hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("socket closed")
        buf += chunk
    return buf


def _send_frame(conn: socket.socket, opcode: int, payload: bytes) -> None:
    header = bytearray([0x80 | opcode])
    if len(payload) < 126:
        header.append(len(payload))
    elif len(payload) <= 0xFFFF:
        header.append(126)
        header += struct.pack(">H", len(payload))
    else:
        header.append(127)
        header += struct.pack(">Q", len(payload))
    conn.sendall(bytes(header) + payload)


def _read_frame(conn: socket.socket):
    """Return (opcode, payload); raises on oversize/closed."""
    b0, b1 = _recv_exact(conn, 2)
    fin, opcode = bool(b0 & 0x80), b0 & 0x0F
    masked, length = bool(b1 & 0x80), b1 & 0x7F
    if length == 126:
        length = struct.unpack(">H", _recv_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", _recv_exact(conn, 8))[0]
    if length > MAX_FRAME_BYTES:
        raise TaskError(f"incoming frame {length} bytes exceeds 16 MiB")
    mask = _recv_exact(conn, 4) if masked else b""
    payload = _recv_exact(conn, length) if length else b""
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload


def handle_connection(conn: socket.socket, model=None) -> None:
    # --- HTTP upgrade handshake (bounded wait; cleared once upgraded) ---
    conn.settimeout(30)
    request = b""
    while b"\r\n\r\n" not in request:
        chunk = conn.recv(4096)
        if not chunk:
            return
        request += chunk
        if len(request) > 65536:
            return
    key = ""
    for line in request.decode("latin-1").split("\r\n"):
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    if not key:
        return
    conn.sendall((
        "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {_ws_accept_key(key)}\r\n\r\n").encode("ascii"))
    conn.settimeout(None)

    send_lock = threading.Lock()

    def send(frame: dict) -> None:
        payload = json.dumps(frame, ensure_ascii=False).encode("utf-8")
        with send_lock:
            _send_frame(conn, 0x1, payload)

    session_holder: dict = {}
    fragments = bytearray()

    def reader() -> None:
        nonlocal fragments
        malformed = 0
        try:
            while True:
                fin, opcode, payload = _read_frame(conn)
                if opcode == 0x8:      # close
                    return
                if opcode == 0x9:      # ping -> pong
                    with send_lock:
                        _send_frame(conn, 0xA, payload)
                    continue
                if opcode in (0x1, 0x2, 0x0):
                    fragments += payload
                    if len(fragments) > MAX_FRAME_BYTES:
                        return
                    if not fin:
                        continue
                    raw, fragments = bytes(fragments), bytearray()
                    try:
                        msg = json.loads(raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        malformed += 1
                        if malformed > 20:
                            return
                        continue
                    if not isinstance(msg, dict):
                        malformed += 1
                        if malformed > 20:
                            return
                        continue
                    if msg.get("type") == "task" and "session" not in session_holder:
                        session = Session(msg, send)
                        session_holder["session"] = session
                        worker = threading.Thread(
                            target=_solve_with_session,
                            args=(session, model), daemon=True)
                        worker.start()
                    elif "session" in session_holder:
                        session_holder["session"].handle_message(msg)
        except (ConnectionError, OSError, TaskError):
            return

    reader()


def _solve_with_session(session: Session, model) -> None:
    if model is None:
        model = OpenAICompatibleClient.from_env(on_usage=session.usage)
    try:
        solve(session, model=model)
    except Cancelled:
        try:
            session.done("Cancelled by evaluator before completion; any "
                         "deliverables already written remain in the workdir.")
        except Exception:
            pass
    except Exception as exc:
        try:
            session.error(f"harness error: {exc}")
        except Exception:
            pass


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", port))
        srv.listen(4)
        while True:
            conn, _ = srv.accept()
            with conn:
                try:
                    handle_connection(conn)
                except (ConnectionError, OSError, TaskError):
                    continue  # one bad connection must not kill the server


if __name__ == "__main__":
    main()
