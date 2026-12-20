#!/usr/bin/env python3
"""Operate a remote Jupyter Server (moark compute instance) via REST + WebSocket.

Zero third-party dependencies: the WebSocket client uses only the standard library.

Environment:
  JLAB_URL   e.g. http://host:port/vm-xxxx/lab   (alias: JLAB)
  JLAB_TOKEN Jupyter token
  JLAB_TIMEOUT optional timeout in seconds (default 600)

Commands:
  doctor | status | ls [path] | run <code> | sh <shell-command>
  put <local> <remote> | get <remote> <local> | kernels | clean

Exit codes: 0 ok, 1 usage/config, 2 auth/HTTP, 3 remote execution error.
"""
import base64
import hashlib
import json
import os
import shlex
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = (os.environ.get("JLAB_URL") or os.environ.get("JLAB") or "").rstrip("/")
TOKEN = os.environ.get("JLAB_TOKEN", "")
TIMEOUT = int(os.environ.get("JLAB_TIMEOUT", "600"))


def set_target(base, token):
    """Programmatically point the client at one instance (used by moark.py)."""
    global BASE, TOKEN
    BASE = (base or "").rstrip("/")
    TOKEN = token or ""
    if "/lab" in BASE:
        BASE = BASE.split("/lab", 1)[0]
    return BASE, TOKEN


def die(msg, code=1):
    print(f"jlab: {msg}", file=sys.stderr)
    raise SystemExit(code)


def envelope(command, data=None, started=None, error=None):
    now = time.time()
    begin = started if started is not None else now
    return {
        "schema_version": "1.0",
        "command": command,
        "success": error is None,
        "error": error,
        "data": data if data is not None else {},
        "started_at": begin,
        "elapsed_seconds": round(max(0.0, now - begin), 3),
    }


def emit_json(command, data=None, started=None, error=None):
    print(json.dumps(envelope(command, data, started, error),
                     ensure_ascii=False, indent=2))


def ws_url(path):
    u = urllib.parse.urlsplit(BASE)
    scheme = "wss" if u.scheme == "https" else "ws"
    target = u.path.rstrip("/") + path
    return urllib.parse.urlunsplit((scheme, u.netloc, target, "", "")) + "?token=" + urllib.parse.quote(TOKEN)


class WS:
    """Minimal RFC 6455 client: text frames, ping/pong, fragmentation, close."""

    def __init__(self, url, timeout=TIMEOUT):
        u = urllib.parse.urlsplit(url)
        self.host = u.hostname
        self.port = u.port or (443 if u.scheme == "wss" else 80)
        self.path = u.path + (("?" + u.query) if u.query else "")
        self.secure = u.scheme == "wss"
        self.timeout = timeout
        self.sock = None
        self._connect()

    def _connect(self):
        s = socket.create_connection((self.host, self.port), timeout=min(self.timeout, 30))
        if self.secure:
            s = ssl.create_default_context().wrap_socket(s, server_hostname=self.host)
        s.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                raise RuntimeError("websocket handshake closed")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0].decode(errors="replace")
        if " 101 " not in status:
            raise RuntimeError("websocket handshake failed: " + status)
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        for line in head.decode(errors="replace").split("\r\n"):
            if line.lower().startswith("sec-websocket-accept:") and line.split(":", 1)[1].strip() != accept:
                raise RuntimeError("websocket accept mismatch")
        self.sock, self._buf = s, rest

    def _recv_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("websocket closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_frame(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + masked)

    def _recv_frame(self):
        b1, b2 = self._recv_exact(2)
        fin, opcode = b1 & 0x80, b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", self._recv_exact(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self._recv_exact(8))[0]
        mask = self._recv_exact(4) if b2 & 0x80 else None
        payload = self._recv_exact(n)
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return fin, opcode, payload

    def send_text(self, text):
        self._send_frame(1, text.encode())

    def recv_text(self):
        parts = []
        while True:
            fin, opcode, payload = self._recv_frame()
            if opcode == 9:
                self._send_frame(10, payload)
                continue
            if opcode in (10, 8):
                if opcode == 8:
                    raise RuntimeError("websocket closed by server")
                continue
            if opcode == 1:
                parts = [payload]
            elif opcode == 0:
                parts.append(payload)
            else:
                continue
            if fin:
                return b"".join(parts).decode(errors="replace")

    def close(self):
        try:
            if self.sock:
                self._send_frame(8, b"")
                self.sock.close()
        except OSError:
            pass
        finally:
            self.sock = None


def api(path, method="GET", payload=None, retries=2, allow_404=False):
    url = f"{BASE}{path}" + ("&" if "?" in path else "?") + "token=" + urllib.parse.quote(TOKEN)
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=min(TIMEOUT, 60)) as r:
                raw = r.read()
            return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            if e.code == 404 and allow_404:
                return None
            if e.code in (401, 403):
                die(f"authentication failed (HTTP {e.code}); check JLAB_TOKEN", 2)
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            die(f"HTTP {e.code} on {method} {path}: {body[:400]}", 2)
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            die(f"cannot reach {urllib.parse.urlsplit(BASE).netloc}: {e.reason}", 2)


def ensure_config():
    if not BASE or not TOKEN:
        die("set JLAB_URL and JLAB_TOKEN")
    if not BASE.startswith(("http://", "https://")):
        die("JLAB_URL must start with http:// or https://")
    if "/lab" in BASE:
        die("JLAB_URL must be the server base without /lab")


_SERVER_ROOT = None


def server_root():
    """The notebook server's root dir (kernel cwd when the session is at root)."""
    global _SERVER_ROOT
    if _SERVER_ROOT is None:
        outputs, failed = execute("import os; print(os.getcwd())", quiet=True)
        text = "".join(v for k, v in outputs if k in ("stdout", "result")).strip()
        line = text.splitlines()[-1].strip() if text else "/"
        if len(line) >= 2 and line[0] == line[-1] and line[0] in "'\"":
            line = line[1:-1]
        _SERVER_ROOT = line or "/"
    return _SERVER_ROOT


def contents_path(path):
    """Map an absolute path onto the Jupyter contents API root, or None."""
    raw = (path or "").strip()
    if raw in ("", "/"):
        return ""
    root = server_root().rstrip("/") or "/"
    target = raw.rstrip("/")
    if target == root:
        return ""
    if root == "/":
        return raw.lstrip("/")
    if target.startswith(root + "/"):
        return target[len(root) + 1:]
    if not raw.startswith("/"):
        return raw.lstrip("/")
    return None


def read_via_kernel(path):
    code = (
        "import base64\n"
        f"print(base64.b64encode(open({path!r}, 'rb').read()).decode())\n"
    )
    outputs, failed = execute(code, quiet=True)
    if failed:
        die(f"cannot read {path}", 3)
    text = "".join(v for k, v in outputs if k in ("stdout", "result")).strip()
    if not text:
        die(f"cannot read {path}", 3)
    try:
        return base64.b64decode(text.splitlines()[-1])
    except ValueError:
        die(f"cannot decode remote file {path}", 3)


def write_via_kernel(path, data):
    payload = base64.b64encode(data).decode()
    code = (
        "import base64, os\n"
        f"p = {path!r}\n"
        "os.makedirs(os.path.dirname(p) or '.', exist_ok=True)\n"
        "open(p, 'wb').write(base64.b64decode(%r))\n" % payload
    )
    _outputs, failed = execute(code, quiet=True)
    if failed:
        die(f"cannot write {path}", 3)


def remote_dir(path):
    mapped = contents_path(path)
    if mapped is None:
        return
    parts = [p for p in mapped.strip("/").split("/") if p]
    for i in range(1, len(parts)):
        sub = "/".join(parts[:i])
        if api("/api/contents/" + sub, allow_404=True) is None:
            api("/api/contents/" + sub, "PUT", {"type": "directory"})


def execute(code, timeout=TIMEOUT, quiet=False):
    s = api("/api/sessions", "POST", {
        "path": f"jlab-{uuid.uuid4().hex[:8]}.ipynb",
        "type": "notebook", "name": "jlab-cli", "kernel": {"name": "python3"},
    })
    kid, sid = s["kernel"]["id"], s["id"]
    ws = None
    outputs, failed = [], False
    try:
        ws = WS(ws_url(f"/api/kernels/{kid}/channels"), timeout=timeout)
        msg_id = uuid.uuid4().hex
        ws.send_text(json.dumps({
            "header": {"msg_id": msg_id, "username": "jlab-cli", "session": sid,
                       "date": "", "msg_type": "execute_request", "version": "5.3"},
            "parent_header": {}, "metadata": {},
            "content": {"code": code, "silent": False, "store_history": True,
                        "user_expressions": {}, "allow_stdin": False,
                        "stop_on_error": True},
            "channel": "shell",
        }))
        while True:
            m = json.loads(ws.recv_text())
            if m.get("parent_header", {}).get("msg_id") != msg_id:
                continue
            t, c = m.get("header", {}).get("msg_type"), m.get("content", {})
            if t == "stream":
                text = c.get("text", "")
                outputs.append((c.get("name", "stdout"), text))
                if not quiet:
                    sys.stdout.write(text) if c.get("name") != "stderr" else sys.stderr.write(text)
            elif t in ("execute_result", "display_data"):
                text = c.get("data", {}).get("text/plain", "")
                outputs.append(("result", text))
                if not quiet:
                    print(text)
            elif t == "clear_output":
                outputs.clear()
            elif t == "error":
                failed = True
                text = "\n".join(c.get("traceback", []))
                outputs.append(("error", text))
                if not quiet:
                    print(text, file=sys.stderr)
            elif t == "status" and c.get("execution_state") == "idle":
                break
    except (RuntimeError, OSError, ValueError, socket.timeout) as e:
        die(f"remote execution failed: {e}", 3)
    finally:
        if ws:
            ws.close()
        try:
            api(f"/api/sessions/{sid}", "DELETE")
        except SystemExit:
            pass
    return outputs, failed


def shell_cmd(cmd, timeout=TIMEOUT):
    b64 = base64.b64encode(cmd.encode()).decode()
    code = (
        "import base64, subprocess, sys\n"
        f"_c = base64.b64decode('{b64}').decode()\n"
        "_r = subprocess.run(_c, shell=True, capture_output=True, text=True)\n"
        "sys.stdout.write(_r.stdout)\n"
        "sys.stderr.write(_r.stderr)\n"
        "print('\\n[jlab exit code: %d]' % _r.returncode)\n"
    )
    outputs, failed = execute(code, timeout)
    for kind, text in outputs:
        if "jlab exit code: 0" in text:
            return
    die("shell command failed", 3)


def cmd_doctor():
    print(f"URL   : {BASE}")
    print(f"Token : {'set (' + str(len(TOKEN)) + ' chars)' if TOKEN else 'MISSING'}")
    st = api("/api/status")
    ks = api("/api/kernelspecs")
    print(f"Status: ok (started {st.get('started')})")
    print(f"Kernels running: {st.get('kernels')}")
    print(f"Kernelspecs: {', '.join(ks.get('kernelspecs', {}).keys()) or 'none'}")


def cmd_status(as_json):
    d = api("/api/status")
    if as_json:
        emit_json("jlab status", d)
    else:
        print(f"started={d.get('started')} kernels={d.get('kernels')} connections={d.get('connections')}")


def cmd_ls(path, as_json):
    mapped = contents_path(path)
    if mapped is None:
        shell_cmd("ls -la " + shlex.quote(path))
        return
    d = api("/api/contents/" + mapped)
    if as_json:
        emit_json("jlab ls", {"path": path, "contents": d})
        return
    items = d.get("content") if isinstance(d.get("content"), list) else [d]
    for i in items:
        print(f"{i.get('type', '?'):10} {i.get('path', '')}")


def cmd_run(code, as_json):
    started = time.time()
    outputs, failed = execute(code, quiet=as_json)
    streams = [{"stream": k, "text": v} for k, v in outputs]
    if as_json:
        error = {"code": "remote_execution_error", "message": "execution raised an error",
                 "retryable": False} if failed else None
        emit_json("jlab run", {"streams": streams}, started, error)
    if failed:
        die("execution raised an error", 3)


def cmd_sh(cmd):
    shell_cmd(cmd)


def cmd_put(local, remote):
    if not os.path.isfile(local):
        die(f"local file not found: {local}")
    data = open(local, "rb").read()
    try:
        body = {"type": "file", "format": "text", "content": data.decode("utf-8")}
    except UnicodeDecodeError:
        body = {"type": "file", "format": "base64", "content": base64.b64encode(data).decode()}
    mapped = contents_path(remote)
    if mapped is None:
        write_via_kernel(remote, data)
    else:
        remote_dir(remote)
        api("/api/contents/" + mapped, "PUT", body)
    print(f"uploaded {local} -> {remote} ({len(data)} bytes)")


def cmd_get(remote, local):
    mapped = contents_path(remote)
    if mapped is None:
        data = read_via_kernel(remote)
    else:
        d = api("/api/contents/" + mapped)
        if d.get("type") == "directory":
            die("remote path is a directory; use ls")
        content = d.get("content", "")
        data = base64.b64decode(content) if d.get("format") == "base64" else content.encode()
    parent = os.path.dirname(os.path.abspath(local))
    if parent:
        os.makedirs(parent, exist_ok=True)
    open(local, "wb").write(data)
    print(f"downloaded {remote} -> {local} ({len(data)} bytes)")


def cmd_kernels(as_json):
    ks = api("/api/kernels")
    if as_json:
        emit_json("jlab kernels", {"kernels": ks})
    else:
        print("\n".join(f"{k['id']}  {k['name']}  {k['execution_state']}" for k in ks))


def cmd_clean(as_json=False):
    ks = api("/api/kernels")
    deleted = []
    for k in ks:
        api(f"/api/kernels/{k['id']}", "DELETE")
        deleted.append(k["id"])
        if not as_json:
            print("deleted", k["id"])
    if not ks and not as_json:
        print("no kernels")
    if as_json:
        emit_json("jlab clean", {"deleted": deleted, "count": len(deleted)})
    return deleted


def main(argv):
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if not argv:
        die("usage: jlab.py <command> [args]")
    cmd, args = argv[0], argv[1:]
    need = {"doctor": 0, "status": 0, "ls": 0, "run": 1, "sh": 1,
            "put": 2, "get": 2, "kernels": 0, "clean": 0}
    if cmd not in need:
        die(f"unknown command: {cmd}")
    if len(args) < need[cmd]:
        die(f"{cmd} needs {need[cmd]} argument(s)")
    if cmd not in ("status", "ls", "kernels", "run"):
        as_json = False
    ensure_config()
    {
        "doctor": cmd_doctor, "status": lambda: cmd_status(as_json),
        "ls": lambda: cmd_ls(args[0] if args else "", as_json),
        "run": lambda: cmd_run(" ".join(args), as_json),
        "sh": lambda: cmd_sh(" ".join(args)),
        "put": lambda: cmd_put(args[0], args[1]),
        "get": lambda: cmd_get(args[0], args[1]),
        "kernels": lambda: cmd_kernels(as_json), "clean": cmd_clean,
    }[cmd]()


if __name__ == "__main__":
    main(sys.argv[1:])
