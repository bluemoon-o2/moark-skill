"""Formatting and pure helpers shared by the moark CLI."""
import os
import time
import urllib.parse
from datetime import datetime

SESSION_COOKIE = "__Secure-next-auth.session-token"
DEFAULT_BASE = "https://moark.com/api/base"
DEFAULT_ACCESS_BASE = "https://api.moark.com/v1"
DEFAULT_CONFIG = os.path.expanduser(
    os.environ.get("MOARK_CONFIG", "~/.config/moark/config.json")
)
SHUTDOWN_RETENTION_HOURS = 36


def disp_width(text):
    import unicodedata

    width = 0
    for ch in str(text):
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def pad(text, width, right=False):
    text = "" if text is None else str(text)
    fill = max(0, width - disp_width(text))
    return (" " * fill + text) if right else (text + " " * fill)


def fit(text, width):
    """Truncate text to a terminal display width, adding an ellipsis."""
    text = str(text)
    if disp_width(text) <= width:
        return text
    out, used = "", 0
    for ch in text:
        cw = disp_width(ch)
        if used + cw > max(0, width - 1):
            break
        out += ch
        used += cw
    return out + "…"


def fmt_cost(value):
    """Format a CNY amount, keeping small per-request prices visible."""
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return "-"
    if num == 0:
        return "¥0"
    digits = 6 if abs(num) < 0.01 else 4
    text = f"{num:.{digits}f}".rstrip("0").rstrip(".")
    return "¥" + text


def human_duration(seconds):
    try:
        total = int(seconds or 0)
    except (TypeError, ValueError):
        return "-"
    if total <= 0:
        return "0m"
    days, total = divmod(total, 86400)
    hours, total = divmod(total, 3600)
    minutes, secs = divmod(total, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes and not days:
        parts.append(f"{minutes}m")
    if not parts:
        parts.append(f"{secs}s")
    return "".join(parts)


def fmt_ms(millis):
    if not millis:
        return "-"
    try:
        return datetime.fromtimestamp(float(millis) / 1000.0).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"


def expiry_text(inst):
    raw = inst.get("expired_at") or inst.get("machine_expired_at")
    text = fmt_ms(raw)
    if text == "-":
        return "-"
    try:
        when = datetime.fromtimestamp(float(raw) / 1000.0)
        if when.timestamp() < time.time():
            return "expired " + text
    except (TypeError, ValueError, OSError):
        pass
    return text


def shutdown_retention_text(inst, hours=SHUTDOWN_RETENTION_HOURS):
    """Describe the disk-retention window of a shut-down instance."""
    if not isinstance(inst, dict) or inst.get("status") != "stopped":
        return "-"
    try:
        stopped = float(inst.get("stopped_at"))
    except (TypeError, ValueError):
        return "-"
    if stopped <= 0:
        return "-"
    release = stopped + float(hours) * 3600.0 * 1000.0
    return (
        f"auto-release ~{fmt_ms(release)} "
        f"({hours}h after shutdown; `moark start` resumes)"
    )


def normalize_cookie(value):
    """Accept a full Cookie header, an @file reference, or a bare token."""
    value = (value or "").strip()
    if not value:
        return ""
    if value.startswith("@"):
        with open(os.path.expanduser(value[1:]), encoding="utf-8") as handle:
            value = handle.read().strip()
    if ";" in value or value.startswith("__Secure-") or "=" in value.split(";")[0]:
        return value
    return f"{SESSION_COOKIE}={value}"


def mask_cookie(cookie):
    if not cookie:
        return "(none)"
    name, _, value = cookie.split(";")[0].partition("=")
    tail = value[-4:] if len(value) > 4 else "****"
    return f"{name}=****{tail} ({len(cookie)} chars)"


def mask_token(token):
    if not token:
        return "(none)"
    tail = token[-4:] if len(token) > 4 else "****"
    return f"****{tail} ({len(token)} chars)"


def props(inst):
    return inst.get("ssh_props") or {}


def ssh_host(inst):
    host = props(inst).get("ssh_host") or ""
    if host.startswith(("http://", "https://")):
        host = urllib.parse.urlsplit(host).hostname or host
    return host


def ssh_argv(inst):
    meta = props(inst)
    host, port, user = ssh_host(inst), meta.get("ssh_port"), meta.get("ssh_user")
    if not (host and user):
        raise ValueError("instance has no SSH endpoint (not started yet?)")
    argv = ["ssh", f"{user}@{host}"]
    if port:
        argv += ["-p", str(port)]
    return argv


def jupyter_base(inst):
    meta = props(inst)
    host = meta.get("jupyter_host") or ssh_host(inst)
    if not host:
        raise ValueError("instance has no Jupyter endpoint (not started yet?)")
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    port = meta.get("jupyter_port")
    parts = urllib.parse.urlsplit(host)
    netloc = parts.netloc
    if port and ":" not in netloc:
        netloc = f"{netloc}:{port}"
    vm_id = meta.get("vm_id") or inst.get("ident")
    if not vm_id:
        raise ValueError("instance record has no vm_id")
    return urllib.parse.urlunsplit(
        (parts.scheme or "http", netloc, f"/{vm_id}".rstrip("/"), "", "")
    )


def jupyter_url(inst, token):
    return jupyter_base(inst) + "/lab?token=" + urllib.parse.quote(token, safe="")


def today_text(ts=None):
    """Return the local day (YYYY-MM-DD) of a timestamp, default now."""
    return datetime.fromtimestamp(time.time() if ts is None else ts).strftime("%Y-%m-%d")


def parse_date(raw, label="date"):
    """Validate a YYYY-MM-DD string used by the usage/log APIs."""
    text = str(raw).strip()
    try:
        when = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"invalid {label} '{raw}' (use YYYY-MM-DD)")
    if when.strftime("%Y-%m-%d") != text:
        raise ValueError(f"invalid {label} '{raw}' (use YYYY-MM-DD)")
    return text


def date_range(from_raw, to_raw, days):
    """Build (from_date, to_date) from explicit flags or a lookback window."""
    to_text = parse_date(to_raw, "--to") if to_raw else today_text()
    if from_raw:
        from_text = parse_date(from_raw, "--from")
    else:
        lookback = max(0, int(days or 0))
        from_text = today_text(time.time() - lookback * 86400)
    if from_text > to_text:
        raise ValueError(f"--from {from_text} is after --to {to_text}")
    return from_text, to_text
