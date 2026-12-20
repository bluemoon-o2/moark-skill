"""Higher-level JupyterLab operations: terminals, detached jobs and verified files.

This module builds on jlab.py (REST + WebSocket) and keeps the CLI modules small.
All remote work runs inside the moark compute container, so terminal sessions and
job state survive a local disconnect and can be inspected from another machine.
"""
import base64
import hashlib
import json
import os
import shlex
import socket
import sys
import time
import urllib.parse
import uuid

import jlab

REMOTE_JOB_ROOT = "~/.local/state/moark/jobs"
REMOTE_JOB_MARKER = "MOARK_JOB_ID"
DEFAULT_JOB_TAIL = 100


# ------------------------------------------------------------- envelopes ----
def envelope(command, data=None, started=None, error=None, code=0):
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


def emit_envelope(command, data=None, started=None, error=None):
    print(json.dumps(envelope(command, data, started, error),
                     ensure_ascii=False, indent=2))


def error_payload(message, code="jlab_error", retryable=False):
    return {
        "code": code,
        "message": str(message),
        "retryable": bool(retryable),
    }


# --------------------------------------------------------------- helpers ----
def validate_job_name(name):
    raw = str(name or "")
    if not 1 <= len(raw) <= 64:
        jlab.die("job name must be 1-64 characters", 1)
    for ch in raw:
        if not (ch.isalnum() or ch in "._-"):
            jlab.die("job name may only use letters, digits, '.', '_' or '-'", 1)
    return raw


def validate_terminal_name(name):
    raw = str(name or "")
    if not raw or len(raw) > 128:
        jlab.die("terminal name must be 1-128 characters", 1)
    for ch in raw:
        if ch in "\r\n\t /\\":
            jlab.die("terminal name contains an invalid character", 1)
    return raw


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    with open(path, "rb") as handle:
        return sha256_bytes(handle.read())


def parse_rest_flags(rest, value_flags=(), bool_flags=()):
    """Split --flag/value tokens from positional args (flags may appear anywhere)."""
    positions = []
    flags = {}
    index = 0
    while index < len(rest):
        item = rest[index]
        if item == "--":
            positions.extend(rest[index + 1:])
            break
        if item in bool_flags:
            flags[item] = True
        elif item in value_flags:
            if index + 1 >= len(rest):
                jlab.die(f"{item} needs a value", 1)
            flags[item] = rest[index + 1]
            index += 1
        elif item.startswith("--") and "=" in item:
            key, value = item.split("=", 1)
            if key in value_flags or key in bool_flags:
                flags[key] = True if key in bool_flags else value
            else:
                positions.append(item)
        else:
            positions.append(item)
        index += 1
    return flags, positions


def _execute_json(code, label, timeout=None):
    outputs, failed = jlab.execute(
        code, timeout=timeout if timeout else jlab.TIMEOUT, quiet=True
    )
    text = "".join(
        value for kind, value in outputs if kind in ("stdout", "result")
    ).strip()
    if failed:
        detail = text.splitlines()[-1] if text else "remote code failed"
        jlab.die(f"{label}: {detail}", 3)
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    jlab.die(f"{label}: remote returned no JSON report", 3)
    return None


def shell_report(command, timeout=None):
    """Run a shell command in a kernel subprocess and return structured output."""
    payload = base64.b64encode(str(command).encode()).decode()
    code = (
        "import base64, json, subprocess, sys\n"
        f"_c = base64.b64decode({payload!r}).decode()\n"
        "_r = subprocess.run(_c, shell=True, capture_output=True, text=True)\n"
        "print(json.dumps({'stdout': _r.stdout or '', 'stderr': _r.stderr or '', 'exit_code': _r.returncode}))\n"
    )
    return _execute_json(code, "shell execution", timeout=timeout)


# ------------------------------------------------------------ terminals ----
def list_terminals():
    data = jlab.api("/api/terminals", allow_404=True)
    if data is None:
        jlab.die("this Jupyter server does not expose /api/terminals", 2)
    if not isinstance(data, list):
        jlab.die("terminal list returned an invalid model", 2)
    return [item for item in data if isinstance(item, dict)]


def create_terminal(name=None):
    payload = {"name": name} if name else {}
    data = jlab.api("/api/terminals", "POST", payload)
    if not isinstance(data, dict) or not data.get("name"):
        jlab.die("terminal creation returned an invalid model", 2)
    return data


def delete_terminal(name):
    encoded = urllib.parse.quote(validate_terminal_name(name), safe="")
    jlab.api("/api/terminals/" + encoded, "DELETE", allow_404=True)


def terminal_ws_url(name):
    encoded = urllib.parse.quote(validate_terminal_name(name), safe="")
    return jlab.ws_url("/terminals/websocket/" + encoded)


def build_terminal_launcher(script):
    """Send a multiline script as one physical terminal command."""
    encoded = base64.b64encode(str(script).encode("utf-8")).decode("ascii")
    return (
        'bash -c "$(printf %s '
        + shlex.quote(encoded)
        + ' | base64 -d)"\n'
    )


def _recv_term_message(ws, deadline):
    if time.time() >= deadline:
        jlab.die("terminal command timed out", 3)
    try:
        raw = ws.recv_text()
    except (socket.timeout, TimeoutError):
        if time.time() >= deadline:
            jlab.die("terminal command timed out", 3)
        return None
    except Exception as exc:
        jlab.die(f"terminal WebSocket receive failed: {exc}", 3)
    try:
        message = json.loads(raw)
    except ValueError:
        jlab.die("terminal returned invalid JSON", 3)
    if not isinstance(message, list) or not message:
        jlab.die("terminal returned an invalid message", 3)
    return message


def terminal_exec(command, name=None, timeout=None, cwd=None, keep=False):
    """Run a shell command in a terminal; create/delete a temporary terminal by default."""
    if not str(command or "").strip():
        jlab.die("terminal command is empty", 1)
    time_limit = float(timeout if timeout else 60)
    created = not name
    term_name = str(name) if name else None
    if created:
        terminal = create_terminal(None)
        term_name = str(terminal["name"])
    else:
        validate_terminal_name(term_name)
    ws = None
    try:
        ws = jlab.WS(terminal_ws_url(term_name), timeout=min(time_limit, 30.0))
        deadline = time.time() + time_limit
        while True:
            message = _recv_term_message(ws, deadline)
            if message is None:
                continue
            if message[0] == "setup":
                break
            if message[0] == "disconnect":
                jlab.die("terminal disconnected during setup", 3)
        ws.send_text(json.dumps(["set_size", 40, 160]))
        ws.send_text(json.dumps(["stdin", "stty -echo 2>/dev/null || true\n"]))
        marker = uuid.uuid4().hex
        start_marker = f"__MOARK_START_{marker}__"
        done_marker = f"__MOARK_DONE_{marker}__"
        body = str(command)
        if cwd:
            body = "cd -- " + shlex.quote(str(cwd)) + " && (\n" + body + "\n)"
        else:
            body = "(\n" + body + "\n)"
        script = (
            f"printf '\\n{start_marker}\\n'\n"
            f"{body}\n"
            "__moark_rc=$?\n"
            "stty echo 2>/dev/null || true\n"
            f"printf '\\n{done_marker}:%s\\n' \"$__moark_rc\"\n"
        )
        ws.send_text(json.dumps(["stdin", build_terminal_launcher(script)]))
        pending = ""
        output = []
        started = False
        while True:
            message = _recv_term_message(ws, deadline)
            if message is None:
                continue
            if message[0] == "disconnect":
                jlab.die("terminal disconnected before completion marker", 3)
            if message[0] != "stdout":
                continue
            text = "".join(str(part) for part in message[1:])
            pending += text
            if not started:
                position = pending.find(start_marker)
                if position < 0:
                    if len(pending) > len(start_marker) + 256:
                        pending = pending[-(len(start_marker) + 256):]
                    continue
                position += len(start_marker)
                while position < len(pending) and pending[position] in "\r\n":
                    position += 1
                pending = pending[position:]
                started = True
            position = pending.find(done_marker + ":")
            if position < 0:
                continue
            tail = pending[position + len(done_marker) + 1:]
            end = 0
            while end < len(tail) and tail[end] not in "\r\n":
                end += 1
            if end == len(tail):
                continue
            code_text = tail[:end].strip()
            digits = code_text[1:] if code_text.startswith("-") else code_text
            if not digits or not digits.isdigit():
                jlab.die("terminal returned an invalid exit code", 3)
            exit_code = int(code_text)
            output.append(pending[:position])
            text_out = "".join(output).replace("\r\n", "\n")
            report = {
                "terminal": term_name,
                "command": str(command),
                "cwd": cwd or "",
                "exit_code": exit_code,
                "output": text_out,
                "temporary": created,
            }
            return report
    except SystemExit:
        raise
    except Exception as exc:
        jlab.die(f"terminal command failed: {exc}", 3)
        return None
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if created and term_name and not keep:
            try:
                delete_terminal(term_name)
            except SystemExit:
                pass


def cmd_terminal(rest, as_json=False):
    if not rest:
        jlab.die("usage: term list | new [name] | send <name> <cmd> | "
                 "run <cmd> | del <name>", 1)
    sub, args = rest[0], rest[1:]
    flags, positions = parse_rest_flags(
        args, value_flags=("--cwd", "--timeout"), bool_flags=("--json", "--keep")
    )
    if flags.get("--json"):
        as_json = True
    started = time.time()
    if sub in ("list", "ls"):
        data = {"terminals": list_terminals()}
        if as_json:
            emit_envelope("jlab term list", data, started)
        else:
            items = data["terminals"]
            if not items:
                print("no named terminals")
            for item in items:
                print(f"{item.get('name', '?')}  {item.get('type', 'terminal')}")
        return
    if sub in ("new", "create", "start"):
        name = positions[0] if positions else None
        if name:
            validate_terminal_name(name)
        report = create_terminal(name)
        if as_json:
            emit_envelope("jlab term new", report, started)
        else:
            print(f"created terminal {report.get('name')}")
        return
    if sub in ("del", "delete", "rm", "kill"):
        if len(positions) != 1:
            jlab.die("term del needs <name>", 1)
        delete_terminal(positions[0])
        data = {"deleted": positions[0]}
        if as_json:
            emit_envelope("jlab term del", data, started)
        else:
            print(f"deleted terminal {positions[0]}")
        return
    if sub in ("send", "exec", "run", "sh"):
        if sub == "send":
            if len(positions) < 2:
                jlab.die("term send needs <name> <command>", 1)
            name, command = positions[0], " ".join(positions[1:])
            keep = True
        else:
            if not positions:
                jlab.die(f"term {sub} needs a command", 1)
            name, command = None, " ".join(positions)
            keep = bool(flags.get("--keep"))
        timeout = int(flags.get("--timeout", 60))
        report = terminal_exec(
            command, name=name, timeout=timeout,
            cwd=flags.get("--cwd"), keep=keep,
        )
        if as_json:
            emit_envelope(f"jlab term {sub}", report, started)
        else:
            if report.get("output"):
                sys.stdout.write(report["output"])
                if not report["output"].endswith("\n"):
                    print()
            if report.get("exit_code"):
                jlab.die(f"terminal command exited {report['exit_code']}", 3)
        return
    jlab.die(f"unknown term action: {sub}", 1)


# ----------------------------------------------------------------- jobs ----
JOB_INSPECTOR = r'''
def _jread(path, default=""):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except (FileNotFoundError, OSError):
        return default

def _jalive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def _jident(pid):
    root = "/proc/" + str(pid)
    try:
        with open(root + "/stat", encoding="utf-8") as handle:
            line = handle.read()
        suffix = line.rsplit(")", 1)[1].split()
        return suffix[19]
    except (FileNotFoundError, PermissionError, OSError, IndexError):
        return None

def _jprocess_details(pid):
    root = "/proc/" + str(pid)
    try:
        with open(root + "/cmdline", "rb") as handle:
            cmdline = [part.decode("utf-8", "replace") for part in handle.read().split(b"\0") if part]
        with open(root + "/environ", "rb") as handle:
            environ = set(handle.read().split(b"\0"))
        return cmdline, environ
    except (FileNotFoundError, PermissionError, OSError):
        return None

def inspect_job(job_dir):
    meta_path = os.path.join(job_dir, "metadata.json")
    if not os.path.isfile(meta_path):
        raise FileNotFoundError("job metadata does not exist")
    with open(meta_path, encoding="utf-8") as handle:
        metadata = json.load(handle)
    pid = int(metadata.get("pid") or 0)
    exit_value = _jread(os.path.join(job_dir, "exit_code"))
    exit_code = int(exit_value) if exit_value else None
    finished_value = _jread(os.path.join(job_dir, "finished_at"))
    finished_at = float(finished_value) if finished_value else None
    cancelled = os.path.isfile(os.path.join(job_dir, "canceled")) or os.path.isfile(os.path.join(job_dir, "cancelled"))
    cancel_requested = os.path.isfile(os.path.join(job_dir, "cancel_requested_at"))
    identity_verified = False
    identity_error = None
    if exit_code is not None:
        status = "cancelled" if cancelled else ("completed" if exit_code == 0 else "failed")
    elif not _jalive(pid):
        status = "lost"
    else:
        expected = str(metadata.get("pid_start_ticks") or "")
        expected_runner = str(metadata.get("runner_path") or "")
        marker = str(metadata.get("identity_marker") or "")
        actual = _jident(pid)
        details = _jprocess_details(pid)
        if not expected or not expected_runner or not marker or actual is None or details is None:
            status = "identity_unverified"
            identity_error = "missing_or_unreadable_identity_metadata"
        elif actual != expected:
            status = "stale_pid"
            identity_error = "pid_start_time_mismatch"
        else:
            cmdline, environ = details
            marker_entry = ("MOARK_JOB_ID=" + marker).encode("utf-8")
            if expected_runner not in cmdline:
                status = "stale_pid"
                identity_error = "runner_path_mismatch"
            elif marker_entry not in environ:
                status = "stale_pid"
                identity_error = "identity_marker_mismatch"
            else:
                try:
                    pgid = os.getpgid(pid)
                except ProcessLookupError:
                    pgid = None
                if pgid is None:
                    status = "lost"
                elif pgid != pid:
                    status = "identity_unverified"
                    identity_error = "process_group_mismatch"
                else:
                    identity_verified = True
                    status = "cancelling" if cancel_requested else "running"
    now = time.time()
    started_at = float(metadata.get("started_at") or 0)
    return {
        "name": metadata.get("name") or os.path.basename(job_dir),
        "status": status, "pid": pid, "exit_code": exit_code,
        "started_at": started_at, "finished_at": finished_at,
        "elapsed_seconds": round((finished_at or now) - started_at, 3),
        "state_dir": job_dir, "cwd": metadata.get("cwd") or "",
        "identity_verified": identity_verified, "identity_error": identity_error,
        "cancel_requested": cancel_requested,
    }
'''


def _job_dir_code(name):
    safe = validate_job_name(name)
    return safe, f"os.path.expanduser(os.path.join({REMOTE_JOB_ROOT!r}, {safe!r}))"


def job_start(name, command, cwd="", timeout=None):
    safe = validate_job_name(name)
    if not str(command or "").strip():
        jlab.die("job command is required", 1)
    marker = uuid.uuid4().hex
    job_expr = f"os.path.expanduser(os.path.join({REMOTE_JOB_ROOT!r}, {safe!r}))"
    code = (
        "import json,os,stat,subprocess,sys,time\n"
        f"name = {safe!r}\n"
        f"command = {str(command)!r}\n"
        f"cwd = {str(cwd or '')!r}\n"
        f"identity_marker = {marker!r}\n"
        f"job_dir = {job_expr}\n"
        "os.makedirs(os.path.dirname(job_dir), mode=0o700, exist_ok=True)\n"
        "try:\n"
        "    os.mkdir(job_dir, 0o700)\n"
        "except FileExistsError:\n"
        "    print('job name already exists', file=sys.stderr)\n"
        "    raise SystemExit(73)\n"
        "command_path = os.path.join(job_dir, 'command.sh')\n"
        "runner_path = os.path.join(job_dir, 'runner.py')\n"
        "stdout_path = os.path.join(job_dir, 'stdout.log')\n"
        "stderr_path = os.path.join(job_dir, 'stderr.log')\n"
        "started = time.time()\n"
        "import shlex\n"
        "command_script = '#!/usr/bin/env bash\\nset +e\\n'\n"
        "if cwd:\n"
        "    command_script += 'cd -- ' + shlex.quote(cwd) + ' || exit 200\\n'\n"
        "command_script += 'exec bash -lc ' + shlex.quote(command) + '\\n'\n"
        "runner_lines = [\n"
        "    '#!/usr/bin/env python3',\n"
        "    'import os,signal,subprocess,time',\n"
        "    " + repr("job_dir = " + job_expr) + ",\n"
        "    'command_path = ' + repr(os.path.join(job_dir, 'command.sh')),\n"
        "    'stdout_path = ' + repr(os.path.join(job_dir, 'stdout.log')),\n"
        "    'stderr_path = ' + repr(os.path.join(job_dir, 'stderr.log')),\n"
        "    'canceled = False',\n"
        "    'child = None',\n"
        "    'def write_atomic(name, value):',\n"
        "    '    temporary = os.path.join(job_dir, name + \".tmp\")',\n"
        "    '    with open(temporary, \"w\", encoding=\"ascii\") as handle:',\n"
        "    '        handle.write(str(value))',\n"
        "    '        handle.flush()',\n"
        "    '        os.fsync(handle.fileno())',\n"
        "    '    os.replace(temporary, os.path.join(job_dir, name))',\n"
        "    'def on_cancel(signum, frame):',\n"
        "    '    global canceled',\n"
        "    '    canceled = True',\n"
        "    '    try:',\n"
        "    '        open(os.path.join(job_dir, \"canceled\"), \"a\").close()',\n"
        "    '    except OSError:',\n"
        "    '        pass',\n"
        "    '    try:',\n"
        "    '        if child is not None:',\n"
        "    '            os.killpg(child.pid, signum)',\n"
        "    '    except (ProcessLookupError, OSError):',\n"
        "    '        pass',\n"
        "    'signal.signal(signal.SIGTERM, on_cancel)',\n"
        "    'signal.signal(signal.SIGINT, on_cancel)',\n"
        "    'with open(stdout_path, \"ab\", buffering=0) as so, open(stderr_path, \"ab\", buffering=0) as se:',\n"
        "    '    child = subprocess.Popen([\"bash\", command_path], cwd=job_dir, stdout=so, stderr=se, start_new_session=True)',\n"
        "    '    rc = child.wait()',\n"
        "    'if canceled:',\n"
        "    '    rc = 143',\n"
        "    'write_atomic(\"exit_code\", rc)',\n"
        "    'write_atomic(\"finished_at\", time.time())',\n"
        "    'raise SystemExit(rc)',\n"
        "]\n"
        "runner_script = '\\n'.join(runner_lines) + '\\n'\n"
        "for path, data in ((command_path, command_script), (runner_path, runner_script)):\n"
        "    with open(path, 'x', encoding='utf-8') as handle:\n"
        "        handle.write(data)\n"
        "    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)\n"
        "environment = dict(os.environ)\n"
        "environment['" + REMOTE_JOB_MARKER + "'] = identity_marker\n"
        "process = subprocess.Popen([sys.executable, runner_path], cwd=job_dir, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=environment)\n"
        "pid = process.pid\n"
        "start_ticks = ''\n"
        "try:\n"
        "    with open('/proc/' + str(pid) + '/stat', encoding='utf-8') as handle:\n"
        "        start_ticks = handle.read().rsplit(')', 1)[1].split()[19]\n"
        "except (FileNotFoundError, OSError, IndexError):\n"
        "    pass\n"
        "metadata = {'name': name, 'cwd': cwd, 'started_at': started, 'pid': pid, 'pid_start_ticks': start_ticks, 'runner_path': runner_path, 'identity_marker': identity_marker}\n"
        "tmp_meta = os.path.join(job_dir, 'metadata.json.tmp')\n"
        "with open(tmp_meta, 'x', encoding='utf-8') as handle:\n"
        "    json.dump(metadata, handle)\n"
        "    handle.flush()\n"
        "    os.fsync(handle.fileno())\n"
        "os.replace(tmp_meta, os.path.join(job_dir, 'metadata.json'))\n"
        "with open(os.path.join(job_dir, 'pid'), 'x', encoding='ascii') as handle:\n"
        "    handle.write(str(pid))\n"
        "print(json.dumps({'name': name, 'status': 'running', 'pid': pid, 'started_at': started, 'state_dir': job_dir, 'identity_verified': bool(start_ticks), 'detached': True}))\n"
    )
    return _execute_json(code, "job start", timeout=timeout)


def job_status(name, timeout=None):
    safe, job_expr = _job_dir_code(name)
    code = (
        "import json,os,sys,time\n"
        f"job_dir = {job_expr}\n"
        + JOB_INSPECTOR +
        "try:\n"
        "    result = inspect_job(job_dir)\n"
        "except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:\n"
        "    print(str(exc), file=sys.stderr)\n"
        "    raise SystemExit(74)\n"
        "print(json.dumps(result))\n"
    )
    return _execute_json(code, "job status", timeout=timeout)


def job_list(timeout=None):
    code = (
        "import json,os,time\n"
        f"root = os.path.expanduser({REMOTE_JOB_ROOT!r})\n"
        + JOB_INSPECTOR +
        "jobs = []\n"
        "if os.path.isdir(root):\n"
        "    for entry in sorted(os.listdir(root)):\n"
        "        job_dir = os.path.join(root, entry)\n"
        "        if not os.path.isdir(job_dir):\n"
        "            continue\n"
        "        try:\n"
        "            jobs.append(inspect_job(job_dir))\n"
        "        except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:\n"
        "            jobs.append({'name': entry, 'status': 'invalid_state', 'state_dir': job_dir, 'identity_verified': False, 'identity_error': str(exc)})\n"
        "jobs.sort(key=lambda item: (-(item.get('started_at') or 0), item.get('name') or ''))\n"
        "print(json.dumps({'jobs': jobs, 'count': len(jobs)}))\n"
    )
    return _execute_json(code, "job list", timeout=timeout)


def job_logs(name, tail=100, timeout=None):
    safe, job_expr = _job_dir_code(name)
    if tail <= 0:
        jlab.die("--tail must be positive", 1)
    code = (
        "import json,os,sys\n"
        f"job_dir = {job_expr}\n"
        f"tail = {int(tail)!r}\n"
        "if not os.path.isdir(job_dir):\n"
        "    print('job does not exist', file=sys.stderr)\n"
        "    raise SystemExit(74)\n"
        "def read_tail(filename):\n"
        "    path = os.path.join(job_dir, filename)\n"
        "    if not os.path.isfile(path):\n"
        "        return ''\n"
        "    with open(path, 'rb') as handle:\n"
        "        data = handle.read()\n"
        "    lines = data.decode('utf-8', errors='replace').splitlines()\n"
        "    return '\\n'.join(lines[-tail:]) + ('\\n' if lines else '')\n"
        f"print(json.dumps({{'name': {safe!r}, 'stdout': read_tail('stdout.log'), 'stderr': read_tail('stderr.log'), 'tail': tail}}))\n"
    )
    return _execute_json(code, "job logs", timeout=timeout)


def job_remove(name, timeout=None):
    safe, job_expr = _job_dir_code(name)
    code = (
        "import json,os,shutil,sys,time\n"
        f"job_dir = {job_expr}\n"
        + JOB_INSPECTOR +
        "try:\n"
        "    result = inspect_job(job_dir)\n"
        "except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:\n"
        "    print(str(exc), file=sys.stderr)\n"
        "    raise SystemExit(74)\n"
        "removable = {'completed', 'failed', 'cancelled', 'lost', 'stale_pid'}\n"
        "if result['status'] not in removable:\n"
        "    print('refusing to remove active or identity-unverified job state', file=sys.stderr)\n"
        "    raise SystemExit(75)\n"
        "previous = result['status']\n"
        "shutil.rmtree(job_dir)\n"
        f"print(json.dumps({{'name': result['name'], 'status': 'removed', 'previous_status': previous, 'state_dir': job_dir}}))\n"
    )
    return _execute_json(code, "job remove", timeout=timeout)


def job_prune(older_than=86400, apply=False, timeout=None):
    if older_than <= 0:
        jlab.die("--older-than must be positive", 1)
    code = (
        "import json,os,shutil,time\n"
        f"root = os.path.expanduser({REMOTE_JOB_ROOT!r})\n"
        f"older_than = {float(older_than)!r}\n"
        f"apply = {bool(apply)!r}\n"
        + JOB_INSPECTOR +
        "cutoff = time.time() - older_than\n"
        "removable = {'completed', 'failed', 'cancelled', 'lost', 'stale_pid'}\n"
        "candidates = []\n"
        "removed = []\n"
        "if os.path.isdir(root):\n"
        "    for entry in sorted(os.listdir(root)):\n"
        "        job_dir = os.path.join(root, entry)\n"
        "        if not os.path.isdir(job_dir):\n"
        "            continue\n"
        "        try:\n"
        "            result = inspect_job(job_dir)\n"
        "        except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError):\n"
        "            continue\n"
        "        reference = result.get('finished_at') or result.get('started_at') or 0\n"
        "        if result['status'] in removable and reference <= cutoff:\n"
        "            candidates.append({'name': result['name'], 'status': result['status'], 'reference_time': reference, 'state_dir': job_dir})\n"
        "            if apply:\n"
        "                shutil.rmtree(job_dir)\n"
        "                removed.append(result['name'])\n"
        "print(json.dumps({'dry_run': not apply, 'older_than_seconds': older_than, 'candidates': candidates, 'candidate_count': len(candidates), 'removed': removed, 'removed_count': len(removed)}))\n"
    )
    return _execute_json(code, "job prune", timeout=timeout)


def job_cancel(name, timeout=15):
    safe, job_expr = _job_dir_code(name)
    if timeout <= 0:
        jlab.die("job cancel timeout must be positive", 1)
    code = (
        "import json,os,signal,sys,time\n"
        f"job_dir = {job_expr}\n"
        f"limit = {float(timeout)!r}\n"
        + JOB_INSPECTOR +
        "try:\n"
        "    result = inspect_job(job_dir)\n"
        "except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:\n"
        "    print(str(exc), file=sys.stderr)\n"
        "    raise SystemExit(74)\n"
        "terminal_states = {'completed', 'failed', 'cancelled', 'lost', 'stale_pid'}\n"
        "signal_sent = False\n"
        "if result['status'] not in terminal_states:\n"
        "    if not result.get('identity_verified'):\n"
        "        print('refusing to cancel: job process identity is not verified', file=sys.stderr)\n"
        "        raise SystemExit(75)\n"
        "    pid = int(result['pid'])\n"
        "    fresh = inspect_job(job_dir)\n"
        "    if not fresh.get('identity_verified') or fresh.get('pid') != pid:\n"
        "        print('refusing to cancel: job process identity changed', file=sys.stderr)\n"
        "        raise SystemExit(75)\n"
        "    os.kill(pid, signal.SIGTERM)\n"
        "    signal_sent = True\n"
        "    with open(os.path.join(job_dir, 'cancel_requested_at'), 'w', encoding='ascii') as handle:\n"
        "        handle.write(str(time.time()))\n"
        "        handle.flush()\n"
        "        os.fsync(handle.fileno())\n"
        "    deadline = time.monotonic() + limit\n"
        "    while time.monotonic() < deadline:\n"
        "        time.sleep(0.2)\n"
        "        result = inspect_job(job_dir)\n"
        "        if result['status'] not in {'running', 'cancelling'}:\n"
        "            break\n"
        "result['signal_sent'] = signal_sent\n"
        "result['cancel_timeout_seconds'] = limit\n"
        "print(json.dumps(result))\n"
    )
    return _execute_json(code, "job cancel", timeout=timeout + 30)


def job_wait(name, timeout=600, intervel=2):
    if timeout <= 0 or intervel <= 0:
        jlab.die("job wait timeout and intervel must be positive", 1)
    deadline = time.time() + timeout
    while True:
        report = job_status(name)
        if report.get("status") not in ("running", "cancelling"):
            report["waited"] = True
            return report
        if time.time() >= deadline:
            jlab.die(f"timed out waiting for job {name!r}; it is still running", 3)
        time.sleep(intervel)


def cmd_job(rest, as_json=False):
    if not rest:
        jlab.die("usage: job start|list|status|logs|wait|cancel|remove|prune ...", 1)
    sub, args = rest[0], rest[1:]
    flags, positions = parse_rest_flags(
        args,
        value_flags=("--tail", "--timeout", "--intervel", "--interval",
                     "--older-than", "--cwd"),
        bool_flags=("--json", "--apply"),
    )
    if flags.get("--json"):
        as_json = True
    started = time.time()
    command_name = "jlab job " + sub
    if sub in ("list", "ls"):
        data = job_list()
        if as_json:
            emit_envelope(command_name, data, started)
        else:
            if not data.get("jobs"):
                print("no jobs")
            for job in data.get("jobs", []):
                print(f"{job.get('name', '?'):20} {job.get('status', '?'):10} "
                      f"pid={job.get('pid', '-')} elapse={job.get('elapsed_seconds', 0)}s")
        return
    if sub in ("start", "new"):
        if len(positions) < 2:
            jlab.die("job start needs <name> <command>", 1)
        name, command = positions[0], " ".join(positions[1:])
        report = job_start(name, command, cwd=flags.get("--cwd", ""))
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            print(f"started job {report.get('name')} pid={report.get('pid')} "
                  f"status={report.get('status')}")
        return
    if sub in ("status", "show"):
        if len(positions) != 1:
            jlab.die("job status needs <name>", 1)
        report = job_status(positions[0])
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            for key in ("name", "status", "pid", "exit_code", "started_at",
                        "finished_at", "elapsed_seconds", "identity_verified",
                        "identity_error", "cwd", "state_dir"):
                print(f"{key:18} {report.get(key, '-')}")
        return
    if sub in ("logs", "log"):
        if len(positions) != 1:
            jlab.die("job logs needs <name>", 1)
        tail = int(flags.get("--tail", 100))
        report = job_logs(positions[0], tail=tail)
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            if report.get("stdout"):
                sys.stdout.write(report["stdout"])
            if report.get("stderr"):
                sys.stderr.write(report["stderr"])
        return
    if sub == "wait":
        if len(positions) != 1:
            jlab.die("job wait needs <name>", 1)
        interval = flags.get("--interval") or flags.get("--intervel") or 2
        report = job_wait(
            positions[0],
            timeout=float(flags.get("--timeout", 600)),
            intervel=float(interval),
        )
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            print(f"{report.get('name')}: {report.get('status')} "
                  f"exit={report.get('exit_code')}")
        return
    if sub in ("cancel", "kill", "stop"):
        if len(positions) != 1:
            jlab.die("job cancel needs <name>", 1)
        report = job_cancel(positions[0], timeout=float(flags.get("--timeout", 15)))
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            print(f"{report.get('name')}: {report.get('status')} "
                  f"signal_sent={report.get('signal_sent')}")
        return
    if sub in ("remove", "rm"):
        if len(positions) != 1:
            jlab.die("job remove needs <name>", 1)
        report = job_remove(positions[0])
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            print(f"removed job {report.get('name')} "
                  f"(previous {report.get('previous_status')})")
        return
    if sub == "prune":
        report = job_prune(
            older_than=float(flags.get("--older-than", 86400)),
            apply=bool(flags.get("--apply")),
        )
        if as_json:
            emit_envelope(command_name, report, started)
        else:
            print(f"candidates: {report.get('candidate_count')} "
                  f"removed: {report.get('removed_count')} "
                  f"(dry_run={report.get('dry_run')})")
            for item in report.get("candidates", []):
                print(f"  {item.get('name')}  {item.get('status')}  "
                      f"{item.get('state_dir')}")
        return
    jlab.die(f"unknown job action: {sub}", 1)


# ------------------------------------------------------ verified files ----
def kernel_path(path):
    mapped = jlab.contents_path(path)
    if mapped is None:
        return path
    root = jlab.server_root().rstrip("/")
    mapped = mapped.lstrip("/")
    if not mapped:
        return root or "/"
    return (root + "/" + mapped) if root else "/" + mapped


def remote_kernel_stat(path, timeout=None):
    real = kernel_path(path)
    code = (
        "import hashlib,json,os,sys\n"
        f"p = {real!r}\n"
        "if os.path.isfile(p):\n"
        "    with open(p,'rb') as handle:\n"
        "        data = handle.read()\n"
        "    print(json.dumps({'path':p,'exists':True,'type':'file','size':len(data),'sha256':hashlib.sha256(data).hexdigest()}))\n"
        "elif os.path.isdir(p):\n"
        "    print(json.dumps({'path':p,'exists':True,'type':'directory','size':0,'sha256':''}))\n"
        "else:\n"
        "    print(json.dumps({'path':p,'exists':False,'type':None,'size':0,'sha256':''}))\n"
    )
    return _execute_json(code, "remote stat", timeout=timeout)


def remote_stat(path, timeout=None):
    mapped = jlab.contents_path(path)
    if mapped is not None:
        info = jlab.api("/api/contents/" + mapped, allow_404=True)
        if info is None:
            return {
                "path": path, "contents_path": mapped, "exists": False,
                "type": None, "size": 0, "sha256": "",
            }
        kind = info.get("type")
        content = info.get("content", "")
        size = info.get("size")
        if not isinstance(size, int):
            if kind == "file":
                try:
                    size = len(base64.b64decode(content)) if info.get("format") == "base64" else len(content.encode())
                except Exception:
                    size = 0
            else:
                size = 0
        report = {
            "path": path, "contents_path": mapped, "exists": True,
            "type": kind, "size": size, "sha256": "",
        }
        if info.get("hash_algorithm") == "sha256" and info.get("hash"):
            report["sha256"] = info.get("hash")
            report["sha256_source"] = "contents_model"
        elif info.get("sha256"):
            report["sha256"] = info.get("sha256")
            report["sha256_source"] = "contents_model"
        elif kind == "file":
            remote = remote_kernel_stat(path, timeout=timeout)
            report["sha256"] = remote.get("sha256", "")
            report["size"] = remote.get("size", size)
            report["sha256_source"] = "kernel"
        return report
    remote = remote_kernel_stat(path, timeout=timeout)
    remote["contents_path"] = None
    remote["path"] = path
    return remote


def cmd_stat(path, as_json=False, timeout=None):
    report = remote_stat(path, timeout=timeout)
    if as_json:
        emit_envelope("jlab stat", report)
    else:
        print(f"path     {report.get('path')}")
        print(f"exists   {report.get('exists')}")
        print(f"type     {report.get('type') or '-'}")
        print(f"size     {report.get('size', 0)}")
        print(f"sha256   {report.get('sha256') or '-'}")
    return report


def cmd_mkdir(path, as_json=False, timeout=None):
    mapped = jlab.contents_path(path)
    if mapped is not None:
        parts = [p for p in mapped.strip("/").split("/") if p]
        current = ""
        for part in parts:
            current = current + "/" + part if current else part
            if jlab.api("/api/contents/" + current, allow_404=True) is None:
                jlab.api("/api/contents/" + current, "PUT", {"type": "directory"})
    else:
        code = (
            "import json,os,shlex\n"
            f"p = {path!r}\n"
            "os.makedirs(p, exist_ok=True)\n"
            "print(json.dumps({'path':p,'type':'directory','created':True}))\n"
        )
        _execute_json(code, "mkdir", timeout=timeout)
    data = {"path": path, "type": "directory", "created": True}
    if as_json:
        emit_envelope("jlab mkdir", data)
    else:
        print(f"directory ready: {path}")
    return data


def cmd_put(local, remote, as_json=False, overwrite=False, timeout=None):
    if not os.path.isfile(local):
        jlab.die(f"local file not found: {local}", 1)
    mapped = jlab.contents_path(remote)
    if mapped is not None and not overwrite:
        existing = jlab.api("/api/contents/" + mapped, allow_404=True)
        if existing is not None and existing.get("type") == "file":
            jlab.die(f"remote file exists: {remote} (pass --overwrite to replace)", 1)
    with open(local, "rb") as handle:
        data = handle.read()
    local_sha = sha256_bytes(data)
    transport = "contents"
    if mapped is None:
        transport = "kernel"
        payload = base64.b64encode(data).decode()
        code = (
            "import base64,os\n"
            f"p = {kernel_path(remote)!r}\n"
            "os.makedirs(os.path.dirname(p) or '.', exist_ok=True)\n"
            "temporary = p + '.part'\n"
            f"with open(temporary, 'wb') as handle:\n"
            f"    handle.write(base64.b64decode({payload!r}))\n"
            "os.replace(temporary, p)\n"
        )
        _outputs, failed = jlab.execute(code, timeout=timeout or jlab.TIMEOUT, quiet=True)
        if failed:
            jlab.die(f"cannot write {remote}", 3)
    else:
        jlab.remote_dir(remote)
        body = {
            "type": "file", "format": "base64",
            "content": base64.b64encode(data).decode(),
        }
        jlab.api("/api/contents/" + mapped, "PUT", body)
    remote_info = remote_stat(remote, timeout=timeout)
    remote_sha = remote_info.get("sha256") or ""
    if not remote_sha:
        jlab.die(f"cannot verify remote sha256 for {remote}", 3)
    if remote_sha != local_sha:
        jlab.die(f"uploaded file hash does not match ({len(data)} bytes)", 3)
    report = {
        "local_path": os.path.abspath(local), "path": remote,
        "size": len(data), "sha256": local_sha,
        "remote_sha256": remote_sha, "hash_match": bool(remote_sha) and remote_sha == local_sha,
        "transport": transport,
    }
    if as_json:
        emit_envelope("jlab put", report)
    else:
        print(f"uploaded {local} -> {remote} ({len(data)} bytes, sha256 {report['sha256'][:12]}...")
        if not report.get("hash_match"):
            print("note: server did not expose a remote sha256; local hash reported")
    return report


def cmd_get(remote, local, as_json=False, overwrite=False, timeout=None):
    if os.path.exists(local) and not overwrite:
        jlab.die(f"local file exists: {local} (pass --overwrite to replace)", 1)
    mapped = jlab.contents_path(remote)
    if mapped is None:
        transport = "kernel"
        payload_code = (
            "import base64,json,os\n"
            f"p = {kernel_path(remote)!r}\n"
            "if not os.path.isfile(p):\n"
            "    print('remote file not found')\n"
            "    raise SystemExit(74)\n"
            "with open(p,'rb') as handle:\n"
            "    data = handle.read()\n"
            "print(json.dumps({'data':base64.b64encode(data).decode()}))\n"
        )
        report = _execute_json(payload_code, "remote read", timeout=timeout)
        data = base64.b64decode(report["data"])
        transport = "kernel"
    else:
        info = jlab.api("/api/contents/" + mapped, allow_404=True)
        if info is None:
            jlab.die(f"remote file not found: {remote}", 2)
        if info.get("type") == "directory":
            jlab.die("remote path is a directory; use ls", 1)
        content = info.get("content", "")
        data = base64.b64decode(content) if info.get("format") == "base64" else content.encode()
        transport = "contents"
    local_sha = sha256_bytes(data)
    remote_info = remote_stat(remote, timeout=timeout)
    remote_sha = remote_info.get("sha256") or ""
    if not remote_sha:
        jlab.die(f"cannot verify remote sha256 for {remote}", 3)
    if remote_sha != local_sha:
        jlab.die("downloaded file hash does not match remote sha256", 3)
    parent = os.path.dirname(os.path.abspath(local))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = local + ".part"
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
    os.replace(tmp, local)
    if sha256_file(local) != local_sha:
        jlab.die(f"written file hash does not match: {local}", 3)
    report = {
        "remote_path": remote, "local_path": os.path.abspath(local),
        "size": len(data), "sha256": local_sha,
        "remote_sha256": remote_sha, "hash_match": bool(remote_sha) and remote_sha == local_sha,
        "transport": transport,
    }
    if as_json:
        emit_envelope("jlab get", report)
    else:
        print(f"downloaded {remote} -> {local} ({len(data)} bytes, sha256 {report['sha256'][:12]}...")
        if not report.get("hash_match"):
            print("note: server did not expose a remote sha256; local hash reported")
    return report


# --------------------------------------------------------- diagnostics ----
def doctor_report(deep=False):
    started = time.time()
    checks = {}
    remediations = []
    if not jlab.BASE or not jlab.TOKEN:
        checks["config"] = "missing"
        remediations.append("run moark jupyter <ident> after starting the instance, or set JLAB_URL/JLAB_TOKEN")
        return {"checks": checks, "remediations": remediations, "url": jlab.BASE}
    checks["config"] = "ok"
    try:
        status = jlab.api("/api/status")
        checks["server_status"] = "ok"
    except SystemExit:
        status = {}
        checks["server_status"] = "failed"
        remediations.append("verify the Jupyter URL and token (moark jupyter <ident>)")
    try:
        specs = jlab.api("/api/kernelspecs")
        checks["kernels"] = "ok" if specs.get("kernelspecs") else "no_kernelspecs"
    except SystemExit:
        specs = {}
        checks["kernels"] = "failed"
    try:
        root = jlab.api("/api/contents/", allow_404=True)
        checks["contents_api"] = "ok" if root is not None else "unsupported"
    except SystemExit:
        checks["contents_api"] = "failed"
    try:
        terms = jlab.api("/api/terminals", allow_404=True)
        checks["terminals_api"] = "ok" if terms is not None else "unsupported"
        if terms is None:
            remediations.append("Jupyter Server terminal API is not exposed; terminals/jobs may be unavailable")
    except SystemExit:
        checks["terminals_api"] = "failed"
    checks["kernels_websocket"] = "ok" if checks.get("kernels") == "ok" else "not_verified"
    checks["jobs_runner"] = "ok" if checks.get("kernels_websocket") == "ok" else "not_verified"
    report = {
        "url": jlab.BASE,
        "token_chars": len(jlab.TOKEN),
        "started": status.get("started") if isinstance(status, dict) else None,
        "kernels_running": status.get("kernels") if isinstance(status, dict) else None,
        "specs": list(specs.get("kernelspecs", {}).keys()) if isinstance(specs, dict) else [],
        "checks": checks,
        "remediations": remediations,
        "elapsed_seconds": round(time.time() - started, 3),
    }
    return report


def cmd_self_test(as_json=False):
    report = doctor_report()
    ok = all(value in ("ok", "no_kernelspecs")
             for value in report.get("checks", {}).values())
    if as_json:
        error = None
        if not ok:
            error = error_payload(
                "one or more Jupyter capabilities are missing or failed",
                "self_test_failed", True,
            )
        emit_envelope("jlab self-test", report, error=error)
    else:
        for key, value in report.get("checks", {}).items():
            print(f"{key:18} {value}")
        for hint in report.get("remediations", []):
            print(f"hint: {hint}")
    if not ok:
        jlab.die("self-test found a failed or missing capability", 2)
