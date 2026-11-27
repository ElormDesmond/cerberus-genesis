"""
Single-instance plumbing for Genesis.

The FIRST Genesis process (usually the one autostarted at login) becomes the
PRIMARY: it owns the brain, memory, voice and orb, and serves a Unix command
socket. Any later launch detects the socket and attaches as a thin terminal
client instead of booting a second, out-of-sync Genesis. One mind, many faces.

Wire protocol: one JSON object per line.
  → {"cmd": "ping"}                          ← {"ok": true, "pong": true}
  → {"cmd": "chat", "text": "...", "source": "Remote"}
                                             ← {"ok": true, "response": "..."}
  → {"cmd": "status"}                        ← {"ok": true, "response": "..."}
  → {"cmd": "shutdown"}                      ← {"ok": true, "response": "..."}
"""
import json
import logging
import os
import socket
import threading

log = logging.getLogger("cerberus.instance")

# NOTE: /tmp/cerberus.sock belongs to the Go sensor — this one is the brain's.
SOCK_PATH = "/tmp/cerberus_genesis_cmd.sock"


def _read_line(sock) -> bytes:
    """Read until newline (responses can be large; chats can take minutes)."""
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = sock.recv(65536)
        if not chunk:
            break
        buf += chunk
    return buf


def send_command(payload: dict, timeout: float = 300.0) -> dict:
    """Send one command to the running primary and return its decoded reply."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(SOCK_PATH)
        s.sendall(json.dumps(payload).encode("utf-8") + b"\n")
        raw = _read_line(s)
    if not raw:
        return {"ok": False, "error": "primary closed the connection"}
    return json.loads(raw.decode("utf-8"))


def primary_running() -> bool:
    """True if a live primary answers a ping. Cleans up stale sockets."""
    if not os.path.exists(SOCK_PATH):
        return False
    try:
        resp = send_command({"cmd": "ping"}, timeout=2.0)
        return bool(resp.get("ok"))
    except Exception:
        # Socket file exists but nobody home — previous run died uncleanly.
        try:
            os.unlink(SOCK_PATH)
        except OSError:
            pass
        return False


class CommandServer:
    """The primary's command socket. Each connection is served on its own
    thread, so a slow LLM turn from one terminal never blocks another."""

    def __init__(self, chat_handler, status_handler=None, shutdown_handler=None):
        self.chat_handler = chat_handler
        self.status_handler = status_handler
        self.shutdown_handler = shutdown_handler
        self._sock = None
        self._running = False

    def start(self):
        try:
            os.unlink(SOCK_PATH)
        except OSError:
            pass
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(SOCK_PATH)
        self._sock.listen(8)
        self._running = True
        threading.Thread(target=self._accept_loop, daemon=True).start()
        log.info("command server listening on %s", SOCK_PATH)

    def stop(self):
        self._running = False
        try:
            if self._sock:
                self._sock.close()
            os.unlink(SOCK_PATH)
        except OSError:
            pass

    def _accept_loop(self):
        while self._running:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break  # socket closed during shutdown
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with conn:
            try:
                raw = _read_line(conn)
                if not raw:
                    return
                req = json.loads(raw.decode("utf-8"))
                cmd = req.get("cmd", "")

                if cmd == "ping":
                    reply = {"ok": True, "pong": True}
                elif cmd == "chat":
                    text = (req.get("text") or "").strip()
                    source = req.get("source") or "Remote"
                    response = self.chat_handler(text, source) if text else ""
                    reply = {"ok": True, "response": response}
                elif cmd == "status":
                    response = self.status_handler() if self.status_handler else "no status handler"
                    reply = {"ok": True, "response": response}
                elif cmd == "shutdown":
                    reply = {"ok": True, "response": "Genesis powering down."}
                else:
                    reply = {"ok": False, "error": f"unknown command: {cmd}"}

                conn.sendall(json.dumps(reply).encode("utf-8") + b"\n")

                # Reply is flushed first so the client sees the farewell.
                if cmd == "shutdown" and self.shutdown_handler:
                    self.shutdown_handler()
            except Exception as e:
                log.error("command server error: %s", e)
                try:
                    conn.sendall(json.dumps({"ok": False, "error": str(e)}).encode() + b"\n")
                except OSError:
                    pass
