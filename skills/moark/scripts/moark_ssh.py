"""SSH commands and tunnels for moark instances (password auth supported)."""
import json
import os
import secrets
import shutil
import signal
import string
import subprocess
import sys
import time

from moark_api import build_client, fail, namespace_of, pick_instance, save_config
from moark_util import ssh_argv

DEFAULT_FORWARD = "8188:127.0.0.1:8188"
SPECIAL = "!@#$%^&*()-_=+[]{};,.?~"
DEFAULT_STATE = os.path.join(
    os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")),
    "moark", "tunnels.json",
)


# ------------------------------------------------------------ password ----
def password_problems(password):
    """Mirror the dashboard's instance-password policy; None when valid."""
    if not 12 <= len(password) <= 32:
        return "length must be 12-32 characters"
    classes = [
        any(c.isupper() for c in password),
        any(c.islower() for c in password),
        any(c.isdigit() for c in password),
        any(c in SPECIAL for c in password),
    ]
    if not (classes[0] and classes[1] and classes[2]) or sum(classes) < 3:
        return "must mix upper, lower, digit (and 3+ classes overall)"
    lowered = password.lower()
    for index in range(len(lowered) - 2):
        if len(set(lowered[index:index + 3])) == 1:
            return "contains three repeated characters"
    for index in range(len(password) - 3):
        window = password[index:index + 4]
        if window.isdigit() or window.isalpha():
            step = ord(window[1]) - ord(window[0])
            if abs(step) == 1 and all(
                ord(window[i + 1]) - ord(window[i]) == step for i in range(3)
            ):
                return "contains four sequential characters"
    rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
    if any(lowered in row or lowered in row[::-1] for row in rows):
        return "is a keyboard pattern"
    for size in range(3, len(lowered) // 2 + 1):
        for start in range(0, len(lowered) - 2 * size + 1):
            if lowered[start:start + size] == lowered[start + size:start + 2 * size]:
                return "contains a repeated pattern"
    return None


def generate_password(length=20):
    # Alphanumeric only: upper+lower+digit already satisfies the dashboard
    # policy (3 classes), and symbol characters were observed to be accepted by
    # PATCH /password but rejected by the container's SSH login.
    alphabet = string.ascii_letters + string.digits
    if not 12 <= length <= 32:
        fail("password length must be 12-32", 1)
    for _ in range(1000):
        chars = [
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.digits),
        ]
        chars += [secrets.choice(alphabet) for _ in range(length - 3)]
        secrets.SystemRandom().shuffle(chars)
        password = "".join(chars)
        if password_problems(password) is None:
            return password
    fail("could not generate a compliant password", 2)
    return ""


def stored_password(cfg, ident):
    return (cfg.get("ssh_passwords") or {}).get(ident)


def resolve_password(args, cfg, ident):
    if getattr(args, "password", None):
        return args.password
    env = os.environ.get("MOARK_SSH_PASSWORD")
    if env:
        return env
    return stored_password(cfg, ident)


def ssh_auth(cmd, password):
    """Prepend sshpass -e when a password is given; return (argv, env)."""
    env = os.environ.copy()
    if not password:
        return cmd, env
    sshpass = shutil.which("sshpass")
    if not sshpass:
        fail("password auth needs sshpass. Install it (apt install sshpass) "
             "or use an SSH key with --identity.", 2)
    env["SSHPASS"] = password
    return [sshpass, "-e"] + cmd, env


def _instance(args):
    client, cfg, _ = build_client(args)
    ns = namespace_of(args, cfg, client)
    return client, cfg, pick_instance(client, ns, args.ident, cfg)


def apply_password(client, cfg, args, inst, password=None):
    """PATCH the instance password and save it; returns the password used."""
    ident = inst.get("ident")
    if password is None:
        password = generate_password(getattr(args, "length", 20))
    problems = password_problems(password)
    if problems:
        fail(f"password rejected by moark policy: {problems}", 1)
    client.request(
        "PATCH",
        f"/market/{cfg.get('namespace') or ''}/instances/{inst.get('id')}/password",
        body={"password": password},
    )
    if not getattr(args, "no_save", False):
        cfg.setdefault("ssh_passwords", {})[ident] = password
        save_config(cfg, args.config)
    return password


def ensure_password(args, client, cfg, inst):
    """Return the SSH password, provisioning one automatically when missing."""
    password = resolve_password(args, cfg, inst.get("ident"))
    if password or getattr(args, "identity", None):
        return password
    if inst.get("status") != "running":
        fail(f"{inst.get('ident')} is {inst.get('status')}; start it first", 2)
    password = apply_password(client, cfg, args, inst)
    print(f"{inst.get('ident')}: no saved password, generated one and saved it "
          f"(view: moark passwd {inst.get('ident')} --show)", file=sys.stderr)
    return password


def cmd_passwd(args):
    client, cfg, inst = _instance(args)
    ident = inst.get("ident")
    passwords = cfg.setdefault("ssh_passwords", {})
    if args.forget:
        passwords.pop(ident, None)
        save_config(cfg, args.config)
        print(f"{ident}: saved SSH password removed")
        return
    if args.show:
        password = passwords.get(ident)
        if not password:
            fail(f"no saved password for {ident}", 1)
        print(password)
        return
    generated = not args.password
    password = apply_password(client, cfg, args, inst, args.password)
    if generated:
        print(f"{ident}: generated password: {password}")
    saved = "" if args.no_save else f" and saved to {args.config} (0600)"
    print(f"{ident}: SSH password set{saved}")



# -------------------------------------------------------------- tunnels ----
def load_tunnels():
    try:
        with open(DEFAULT_STATE, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_tunnels(items):
    os.makedirs(os.path.dirname(DEFAULT_STATE), exist_ok=True)
    tmp = DEFAULT_STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(items, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, DEFAULT_STATE)


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError):
        return False


def validate_forward(spec):
    parts = spec.split(":")
    if len(parts) not in (3, 4):
        fail(f"bad forward '{spec}'; use [bind:]local:host:remote, "
             "e.g. 8188:127.0.0.1:8188", 1)
    local_index = 0 if len(parts) == 3 else 1
    for value in (parts[local_index], parts[-1]):
        try:
            port = int(value)
        except ValueError:
            fail(f"bad port in forward '{spec}'", 1)
        if not 0 < port < 65536:
            fail(f"port out of range in forward '{spec}'", 1)
    return spec


def tunnel_forwards(args):
    forwards = list(getattr(args, "forward", None) or [])
    for port in getattr(args, "port", None) or []:
        forwards.append(f"{port}:127.0.0.1:{port}")
    if not forwards:
        forwards = [DEFAULT_FORWARD]
    bind = getattr(args, "bind", None)
    result = []
    for spec in forwards:
        if bind and len(spec.split(":")) == 3:
            spec = f"{bind}:{spec}"
        result.append(validate_forward(spec))
    return result


def build_tunnel_argv(inst, forwards, password=None, identity=None,
                      strict=False, gateway=False, verbose=False):
    base = ssh_argv(inst)
    cmd = list(base)
    if identity:
        cmd += ["-i", identity, "-o", "IdentitiesOnly=yes"]
    cmd += [
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "ConnectTimeout=15",
        "-o", "LogLevel=ERROR",
    ]
    if not strict:
        cmd += ["-o", "StrictHostKeyChecking=accept-new"]
    if verbose:
        cmd += ["-v"]
    if gateway:
        cmd += ["-g"]
    for spec in forwards:
        cmd += ["-L", spec]
    cmd += ["-N"]
    return ssh_auth(cmd, password)


def _tail(path, lines=15):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return "".join(handle.readlines()[-lines:])
    except OSError:
        return ""


def start_background(inst, argv, env, forwards, log_path):
    os.makedirs(os.path.dirname(log_path), mode=0o700, exist_ok=True)
    handle = open(log_path, "ab", buffering=0)
    handle.write(f"\n--- {time.strftime('%F %T')} {inst.get('ident')} "
                 f"{' '.join(forwards)} ---\n".encode())
    proc = subprocess.Popen(
        argv, env=env, stdin=subprocess.DEVNULL, stdout=handle,
        stderr=subprocess.STDOUT, start_new_session=True,
    )
    time.sleep(1.5)
    if proc.poll() is not None:
        fail(f"tunnel exited immediately (code {proc.returncode}).\n"
             f"log {log_path}:\n{_tail(log_path)}", 2)
    items = [item for item in load_tunnels()
             if not (item.get("ident") == inst.get("ident")
                     and item.get("forwards") == forwards)]
    items.append({
        "ident": inst.get("ident"), "pid": proc.pid, "forwards": forwards,
        "log": log_path, "started": int(time.time()),
    })
    save_tunnels(items)
    print(f"tunnel up: pid {proc.pid}")
    print(f"forwards : {', '.join(forwards)}")
    print(f"log      : {log_path}")
    print("stop with: moark tunnels kill " + inst.get("ident"))


def cmd_tunnel(args):
    client, cfg, inst = _instance(args)
    if inst.get("status") != "running":
        fail(f"{inst.get('ident')} is {inst.get('status')}; start it first", 2)
    password = ensure_password(args, client, cfg, inst)
    forwards = tunnel_forwards(args)
    argv, env = build_tunnel_argv(
        inst, forwards, password=password, identity=args.identity,
        strict=args.strict, gateway=args.gateway, verbose=args.verbose,
    )
    if args.background and not password and not args.identity:
        fail("background tunnels need a password or --identity", 1)
    if not shutil.which(argv[0]):
        fail("ssh is not installed", 2)
    print(" ".join(argv), file=sys.stderr)
    if args.background:
        log_path = os.path.expanduser(
            args.log or os.path.join(os.path.dirname(DEFAULT_STATE),
                                     f"tunnel-{inst.get('ident')}.log")
        )
        start_background(inst, argv, env, forwards, log_path)
        return
    raise SystemExit(subprocess.call(argv, env=env))


def cmd_tunnels(args):
    items = load_tunnels()
    live = []
    for item in items:
        item["alive"] = alive(item.get("pid"))
        if item["alive"]:
            live.append(item)
    if args.tunnels_cmd == "list":
        if args.json:
            print(json.dumps(live, ensure_ascii=False, indent=2))
        elif not live:
            print("no active tunnels")
        else:
            for item in live:
                print(f"{item.get('ident'):16} pid={item.get('pid'):<8} "
                      f"{','.join(item.get('forwards', []))}  log={item.get('log')}")
        if not args.no_prune:
            save_tunnels(live)
        return
    target = args.target
    if not target:
        fail("tunnels kill needs <ident|pid|all>", 1)
    if target == "all":
        selected = live
    else:
        selected = [item for item in live
                    if str(item.get("pid")) == target
                    or str(item.get("ident", "")).startswith(target)]
    if not selected:
        fail(f"no active tunnel matching {target}", 1)
    for item in selected:
        try:
            os.kill(int(item["pid"]), signal.SIGTERM)
        except ProcessLookupError:
            pass
        print(f"stopped {item.get('ident')} (pid {item.get('pid')})")
    time.sleep(0.5)
    remaining = [item for item in live if alive(item.get("pid"))]
    save_tunnels(remaining)
    if remaining:
        fail("some tunnels are still running: "
             + ", ".join(str(item.get("pid")) for item in remaining), 2)


# ------------------------------------------------------------------ ssh ----
def cmd_ssh(args):
    client, cfg, inst = _instance(args)
    if not (args.shell or args.tunnel or args.forward or args.remote_cmd):
        print(" ".join(ssh_argv(inst)))
        if stored_password(cfg, inst.get("ident")):
            print(f"# saved password: moark passwd {inst.get('ident')} --show",
                  file=sys.stderr)
        return
    argv = ssh_argv(inst)
    password = ensure_password(args, client, cfg, inst)
    if args.identity:
        argv += ["-i", args.identity]
    argv += ["-o", "LogLevel=ERROR"]
    if password:
        argv, env = ssh_auth(argv, password)
    else:
        env = os.environ.copy()
    for spec in args.forward:
        argv += ["-L", validate_forward(spec)]
    if args.tunnel or (args.forward and not (args.shell or args.remote_cmd)):
        raise SystemExit(subprocess.call(argv + ["-CNg"], env=env))
    if args.shell:
        raise SystemExit(subprocess.call(argv + ["-t"], env=env))
    raise SystemExit(subprocess.call(argv + [" ".join(args.remote_cmd)], env=env))
