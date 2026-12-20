"""Moark HTTP client, authentication and instance lookups."""
import glob
import gzip
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

import jlab
from moark_util import (
    DEFAULT_ACCESS_BASE,
    DEFAULT_BASE,
    DEFAULT_CONFIG,
    SESSION_COOKIE,
    normalize_cookie,
)

CHROME_VERSION = "142.0.0.0"
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    f"(KHTML, like Gecko) Chrome/{CHROME_VERSION} Safari/537.36"
)


def browser_headers(namespace=None):
    ns = (namespace or "").strip("/")
    referer = (
        f"https://moark.com/{ns}/dashboard/compute/instances"
        if ns
        else "https://moark.com/"
    )
    return {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Origin": "https://moark.com",
        "Referer": referer,
        "sec-ch-ua": f'"Chromium";v="{CHROME_VERSION.split(".")[0]}", '
                     f'"Google Chrome";v="{CHROME_VERSION.split(".")[0]}", '
                     '"Not-A.Brand";v="99"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Linux"',
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "Priority": "u=1, i",
        "DNT": "1",
    }


class MoarkError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def fail(message, code=1):
    raise MoarkError(message, code)


def info(message):
    print(message, file=sys.stderr)


# ---------------------------------------------------------------- config ----
def load_config(path=DEFAULT_CONFIG):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        fail(f"cannot read config {path}: {exc}", 1)
    return {}


def save_config(cfg, path=DEFAULT_CONFIG):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cfg, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# --------------------------------------------------------------- cookies ----
def firefox_profiles():
    roots = [
        os.path.expanduser("~/snap/firefox/common/.mozilla/firefox"),
        os.path.expanduser("~/.var/app/org.mozilla.firefox/.mozilla/firefox"),
        os.path.expanduser("~/.mozilla/firefox"),
    ]
    forced = os.environ.get("MOARK_FIREFOX_PROFILE")
    if forced:
        path = os.path.abspath(os.path.expanduser(forced))
        if path.endswith("cookies.sqlite"):
            return [os.path.dirname(path)]
        return [path]
    profiles = []
    for root in roots:
        for path in glob.glob(os.path.join(root, "*")):
            if os.path.isfile(os.path.join(path, "cookies.sqlite")):
                profiles.append(path)
    return profiles


def firefox_cookie(name=SESSION_COOKIE):
    """Return (cookie_header, profile_path) with every moark.com cookie."""
    for profile in firefox_profiles():
        src = os.path.join(profile, "cookies.sqlite")
        with tempfile.TemporaryDirectory(prefix="moark-ff-") as tmp:
            dst = os.path.join(tmp, "cookies.sqlite")
            try:
                shutil.copy2(src, dst)
                for suffix in ("-wal", "-shm"):
                    if os.path.exists(src + suffix):
                        shutil.copy2(src + suffix, dst + suffix)
                con = sqlite3.connect(dst)
                rows = con.execute(
                    "SELECT host, name, value FROM moz_cookies "
                    "WHERE host IN ('.moark.com', 'moark.com') "
                    "ORDER BY lastAccessed DESC"
                ).fetchall()
                if not any(cookie_name == name for _, cookie_name, _ in rows):
                    rows = con.execute(
                        "SELECT host, name, value FROM moz_cookies "
                        "WHERE host = 'ai.gitee.com' ORDER BY lastAccessed DESC"
                    ).fetchall()
                con.close()
            except (OSError, sqlite3.Error):
                continue
            values = {}
            for _host, cookie_name, value in rows:
                values.setdefault(cookie_name, value)
            if name not in values:
                continue
            ordered = [f"{name}={values.pop(name)}"]
            ordered += [f"{key}={value}" for key, value in values.items()]
            return "; ".join(ordered), profile
    return "", ""


def resolve_cookie(args, cfg, allow_firefox=True, allow_missing=False):
    if getattr(args, "cookie_file", None):
        return normalize_cookie("@" + args.cookie_file), "--cookie-file"
    if getattr(args, "cookie", None):
        return normalize_cookie(args.cookie), "--cookie"
    if getattr(args, "session_token", None):
        return normalize_cookie(args.session_token), "--session-token"
    env = os.environ.get("MOARK_COOKIE") or os.environ.get("MOARK_SESSION_TOKEN")
    if env:
        return normalize_cookie(env), "environment"
    if cfg.get("cookie"):
        return normalize_cookie(cfg["cookie"]), "config"
    if allow_firefox:
        cookie, profile = firefox_cookie()
        if cookie:
            return cookie, f"firefox:{profile}"
    if allow_missing:
        return "", ""
    fail(
        "no moark credentials found.\n"
        "  Run: moark auth set --from-firefox\n"
        "  or : moark auth set --session-token <token>\n"
        "  or : moark auth set --access-token <token>\n"
        "  or : export MOARK_COOKIE='__Secure-next-auth.session-token=...'\n"
        "  or : export MOARK_TOKEN=<openapi-access-token>",
        2,
    )
    return "", ""


def resolve_access_token(args, cfg):
    explicit = getattr(args, "access_token", None)
    if explicit:
        return str(explicit).strip(), "--access-token"
    env = os.environ.get("MOARK_TOKEN") or os.environ.get("MOARK_ACCESS_TOKEN")
    if env:
        return env.strip(), "environment"
    if cfg.get("access_token"):
        return str(cfg["access_token"]).strip(), "config"
    return "", ""


# ------------------------------------------------------------------ HTTP ----
class Client:
    def __init__(self, cookie, base=DEFAULT_BASE, timeout=30, retries=2,
                 namespace=None, token=None,
                 access_base=DEFAULT_ACCESS_BASE):
        self.cookie = cookie
        self.token = token or ""
        self.base = (base or DEFAULT_BASE).rstrip("/")
        self.access_base = (access_base or DEFAULT_ACCESS_BASE).rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.namespace = namespace

    def _headers(self, path):
        match = re.match(r"^/market/([^/]+)/", path or "")
        namespace = match.group(1) if match else self.namespace
        headers = browser_headers(namespace)
        if self.cookie:
            headers["Cookie"] = self.cookie
        return headers

    def openapi_request(self, method, path, query=None, body=None, raw=False):
        """Call the official OpenAPI v1 with Bearer access-token auth."""
        if not self.token:
            fail(
                "no official OpenAPI access token; pass --access-token or set "
                "MOARK_TOKEN (create one in dashboard Settings -> Access Tokens)",
                2,
            )
        url = self.access_base + path
        if query:
            clean = {key: val for key, val in query.items() if val is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean, doseq=True)
        headers = {
            "User-Agent": "moark-cli/1.0",
            "Accept": "application/json, text/plain, */*",
            "Authorization": f"Bearer {self.token}",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if method != "GET":
            time.sleep(float(os.environ.get("MOARK_MUTATION_DELAY", "0.6")))
        last = None
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(
                url, data=data, headers=headers, method=method
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = resp.read()
                    encoding = resp.headers.get("Content-Encoding")
                    if encoding == "gzip":
                        payload = gzip.decompress(payload)
                    elif encoding == "deflate":
                        payload = zlib.decompress(payload)
                    text = payload.decode("utf-8", "replace")
                    ctype = resp.headers.get("Content-Type", "")
                if raw:
                    return text
                if not text:
                    return {}
                if "json" not in ctype:
                    try:
                        return json.loads(text)
                    except ValueError:
                        return text
                try:
                    return json.loads(text)
                except ValueError:
                    return text
            except urllib.error.HTTPError as exc:
                body_bytes = exc.read()
                try:
                    body_bytes = gzip.decompress(body_bytes)
                except gzip.BadGzipFile:
                    pass
                text = body_bytes.decode("utf-8", "replace")
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    last = exc
                    time.sleep(0.7 * (attempt + 1))
                    continue
                fail(self._openapi_error(exc.code, text), 2)
            except urllib.error.URLError as exc:
                last = exc
                if attempt < self.retries:
                    time.sleep(0.7 * (attempt + 1))
                    continue
                fail(f"cannot reach {self.access_base}: {exc.reason}", 2)
        fail(f"OpenAPI request failed: {last}", 2)
        return None

    @staticmethod
    def _openapi_error(code, text):
        message = ""
        try:
            payload = json.loads(text)
            if isinstance(payload, dict):
                message = payload.get("message") or payload.get("msg") or ""
                if not message and isinstance(payload.get("error"), dict):
                    message = payload["error"].get("message", "")
        except ValueError:
            lines = text.strip().splitlines()
            message = lines[0][:300] if lines else ""
        if code == 401:
            return (
                "OpenAPI authentication failed (HTTP 401). The access token is "
                "invalid or expired; update it with "
                "`moark auth set --access-token <token>`.")
        if code == 403:
            return (
                f"OpenAPI HTTP 403: {message or 'forbidden'}\n"
                "  the access token has no permission for this operation; "
                "check its permission and service scope in the dashboard.")
        return f"OpenAPI HTTP {code}: {message or 'request failed'}"

    def request(self, method, path, query=None, body=None, raw=False):
        if not self.cookie:
            fail(
                "this command needs a dashboard session cookie. The official "
                "OpenAPI access token covers instance listing/lifecycle, SSH "
                "metadata and Jupyter (via ssh_props), but not dashboard-only "
                "operations.\n"
                "  Run: moark auth set --from-firefox\n"
                "  or : moark auth set --session-token <token>",
                2,
            )
        url = self.base + path
        if query:
            clean = {key: val for key, val in query.items() if val is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean, doseq=True)
        headers = self._headers(path)
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if method != "GET":
            # Pace mutations like a human so risk control does not see a burst.
            time.sleep(float(os.environ.get("MOARK_MUTATION_DELAY", "0.6")))
        last = None
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = resp.read()
                    encoding = resp.headers.get("Content-Encoding")
                    if encoding == "gzip":
                        payload = gzip.decompress(payload)
                    elif encoding == "deflate":
                        payload = zlib.decompress(payload)
                    text = payload.decode("utf-8", "replace")
                    ctype = resp.headers.get("Content-Type", "")
                if raw:
                    return text
                if "json" not in ctype:
                    try:
                        return json.loads(text)
                    except ValueError:
                        return text
                return json.loads(text) if text else {}
            except urllib.error.HTTPError as exc:
                raw = exc.read()
                try:
                    raw = gzip.decompress(raw)
                except gzip.BadGzipFile:
                    pass
                text = raw.decode("utf-8", "replace")
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    last = exc
                    time.sleep(0.7 * (attempt + 1))
                    continue
                fail(self._http_error(exc.code, text), 2)
            except urllib.error.URLError as exc:
                last = exc
                if attempt < self.retries:
                    time.sleep(0.7 * (attempt + 1))
                    continue
                fail(f"cannot reach {self.base}: {exc.reason}", 2)
        fail(f"request failed: {last}", 2)
        return None

    @staticmethod
    def _http_error(code, text):
        message = ""
        try:
            payload = json.loads(text)
            if isinstance(payload, dict):
                message = payload.get("message") or payload.get("msg") or ""
                if not message and isinstance(payload.get("error"), dict):
                    message = payload["error"].get("message", "")
        except ValueError:
            lines = text.strip().splitlines()
            message = lines[0][:300] if lines else ""
        if code == 401 or (code == 403 and not message):
            return (
                f"authentication failed (HTTP {code}). The session cookie is "
                "missing or expired; run `moark auth set --from-firefox`."
            )
        if code == 403:
            hint = ""
            lower = message.lower()
            if ("权限" in message or "forbidden" in lower
                    or "permission" in lower or "denied" in lower):
                hint = (
                    "\n  the account has no permission for this resource; "
                    "organization/team commands need an organization namespace "
                    "(pass --namespace <org>, see `moark teems orgs`)."
                )
            return f"HTTP 403: {message}{hint}"
        if "风控" in message or "安全" in message:
            return (
                f"HTTP {code}: {message}\n"
                "  moark risk control fired. Open the dashboard in the browser "
                "once (to refresh the BEC cookie), then re-run "
                "`moark auth set --from-firefox`; avoid rapid start/stop loops."
            )
        return f"HTTP {code}: {message or 'request failed'}"


def build_client(args):
    cfg = load_config(getattr(args, "config", DEFAULT_CONFIG))
    token, access_source = resolve_access_token(args, cfg)
    cookie, cookie_source = resolve_cookie(
        args, cfg, allow_firefox=not token, allow_missing=True
    )
    if not cookie and not token:
        resolve_cookie(args, cfg)  # emits the combined credential hint
    base = (
        getattr(args, "base", None)
        or os.environ.get("MOARK_BASE")
        or cfg.get("base")
        or DEFAULT_BASE
    )
    access_base = (
        getattr(args, "access_base", None)
        or os.environ.get("MOARK_OPENAPI_BASE")
        or cfg.get("access_base")
        or DEFAULT_ACCESS_BASE
    )
    timeout = int(getattr(args, "timeout", None) or 30)
    namespace = getattr(args, "namespace", None) or cfg.get("namespace")
    sources = []
    if cookie:
        sources.append(cookie_source)
    if token:
        sources.append("access-token:" + access_source)
    source = " + ".join(sources)
    client = Client(
        cookie, base, timeout, namespace=namespace, token=token,
        access_base=access_base,
    )
    return client, cfg, source


# ------------------------------------------------------------- instances ----
def namespace_of(args, cfg, client):
    ns = getattr(args, "namespace", None) or os.environ.get("MOARK_NAMESPACE")
    ns = ns or cfg.get("namespace")
    if not ns:
        if getattr(client, "token", None) and not getattr(client, "cookie", None):
            return ""
        try:
            me = client.request("GET", "/userinfo")
            ns = (me.get("namespace_path") or me.get("username") or "").strip()
        except MoarkError:
            ns = ""
    if not ns and not (
        getattr(client, "token", None) and not getattr(client, "cookie", None)
    ):
        fail("cannot determine namespace; pass --namespace <path>", 1)
    return ns


def list_instances(client, ns, creator=None):
    if getattr(client, "token", None):
        data = client.openapi_request("GET", "/compute/instances")
        if isinstance(data, dict):
            data = data.get("data") or data.get("items") or data.get("instances") or []
        items = data if isinstance(data, list) else []
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            rec = dict(item)
            rec["ident"] = item.get("ident") or item.get("id")
            out.append(rec)
        if creator is not None:
            if out and not any("creator" in i for i in out):
                fail(
                    "--creator filtering needs a dashboard session cookie "
                    "(OpenAPI instance records have no creator field)",
                    1,
                )
            out = [i for i in out if str(i.get("creator")) == str(creator)]
        return out
    query = {"creator": creator} if creator else None
    data = client.request("GET", f"/market/{ns}/instances", query=query)
    if isinstance(data, dict):
        data = data.get("data") or data.get("items") or data.get("instances") or []
    return data if isinstance(data, list) else []


def aliases_of(cfg):
    if not isinstance(cfg, dict):
        return {}
    values = cfg.get("aliases")
    return values if isinstance(values, dict) else {}


alieses_of = aliases_of


def resolve_instance_ref(instances, ref):
    """Return (instance, None) or (None, (kind, message)) for a selector."""
    raw = str(ref or "")
    for inst in instances:
        if str(inst.get("id")) == raw:
            return inst, None
    for inst in instances:
        if inst.get("ident") == raw:
            return inst, None
    matches = [i for i in instances if str(i.get("ident", "")).startswith(raw)]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        idents = ", ".join(str(item.get("ident")) for item in matches)
        return None, ("ambiguous", f"ambiguous instance '{ref}': {idents}")
    return None, ("missing", f"instance not found: {ref}")


def pick_instance(client, ns, ref, cfg=None):
    instances = list_instances(client, ns)
    selector = ref
    aliases = alieses_of(cfg)
    if selector in aliases:
        selector = aliases.get(selector)
    match, problem = resolve_instance_ref(instances, selector)
    if match is not None:
        return match
    kind, message = problem or ("missing", f"instance not found: {ref}")
    if alias_ref := (ref in aliases):
        message = f"alias '{ref}' -> '{aliases.get(ref)}': {message}"
    fail(message, 1)
    return None


def instance_id(inst):
    return inst.get("id")


def wait_status(client, ns, inst_id, wanted, timeout=600, label=""):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        current = next(
            (i for i in list_instances(client, ns) if str(i.get("id")) == str(inst_id)),
            None,
        )
        if current is None:
            fail(f"instance {inst_id} disappeared", 2)
        status = current.get("status")
        if status != last:
            info(f"{label or inst_id}: {status}")
            last = status
        if status in wanted:
            return current
        if status == "failed" and "failed" not in wanted:
            fail(f"instance entered failed state: {label or inst_id}", 2)
        time.sleep(3)
    fail(f"timed out after {timeout}s waiting for {label or inst_id}", 2)
    return None


def action(client, ns, inst, verb, body=None, wait=False, timeout=600, quiet=False):
    label = inst.get("ident")
    wanted = {
        "start-with-gpu": "running",
        "start-without-gpu": "running",
        "reboot": "running",
        "shutdown": "stopped",
    }.get(verb)
    if getattr(client, "token", None):
        mapping = {
            "start-with-gpu": ("start", {"with_gpu": "true"}),
            "start-without-gpu": ("start", {"with_gpu": "false"}),
            "shutdown": ("shutdown", {}),
            "reboot": ("reboot", {}),
        }
        if verb not in mapping:
            fail(f"OpenAPI does not support lifecycle action: {verb}", 1)
        api_action, extra = mapping[verb]
        query = {"ids": str(instance_id(inst))}
        query.update(extra)
        result = client.openapi_request(
            "POST", f"/compute/instances/{api_action}", query=query
        )
        if wait and wanted:
            if verb == "reboot":
                time.sleep(3)
            return wait_status(
                client, ns, instance_id(inst), {wanted}, timeout, label
            )
        if not quiet:
            print(f"{label}: {verb} requested")
        return result
    path = f"/market/{ns}/instances/{instance_id(inst)}/{verb}"
    result = client.request("POST", path, body=body)
    if wait and wanted:
        if verb == "reboot":
            time.sleep(3)
        return wait_status(client, ns, instance_id(inst), {wanted}, timeout, label)
    if not quiet:
        print(f"{label}: {verb} requested")
    return result


def _openapi_jupyter_token(client, inst):
    data = client.openapi_request(
        "GET", "/compute/instances/jupyter-token",
        query={"ids": str(instance_id(inst))},
    )
    if isinstance(data, str) and data.strip():
        return data.strip()
    candidates = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    target = str(instance_id(inst))
    for item in candidates:
        if not isinstance(item, dict):
            continue
        item_id = item.get("id") or item.get("instance_id")
        if item_id is not None and str(item_id) != target:
            continue
        if item.get("success") is False:
            fail(
                f"OpenAPI jupyter-token failed: "
                f"{item.get('error') or item.get('message') or 'unknown error'}",
                2,
            )
        token = (
            item.get("jupyter_token")
            or item.get("jupyterToken")
            or item.get("token")
            or (item.get("ssh_props") or {}).get("jupyter_token")
        )
        if token:
            return str(token)
    fail("OpenAPI jupyter-token returned no token", 2)
    return ""


def jupyter_token(client, ns, inst):
    embedded = (inst.get("ssh_props") or {}).get("jupyter_token")
    if embedded:
        return embedded
    if not getattr(client, "cookie", None):
        if getattr(client, "token", None):
            return _openapi_jupyter_token(client, inst)
        fail(
            "instance record has no jupyter_token; a dashboard session cookie "
            "is needed to fetch one from the dashboard API",
            2,
        )
    last = None
    for attempt in range(3):
        try:
            text = client.request(
                "GET",
                f"/market/{ns}/instances/{instance_id(inst)}/jupyter-token",
                raw=True,
            ).strip()
            break
        except MoarkError as exc:
            last = exc
            if attempt < 2:
                time.sleep(2 + attempt)
    else:
        raise last
    if not text:
        fail("empty Jupyter token response", 2)
    if text[0] in "\"'":
        try:
            text = json.loads(text)
        except ValueError:
            text = text.strip("\"'")
    return text


def prepare_jlab(args, client, ref):
    cfg = load_config(getattr(args, "config", DEFAULT_CONFIG))
    if getattr(client, "cookie", None):
        ns = namespace_of(args, cfg, client)
    else:
        ns = ""
    inst = pick_instance(client, ns, ref, cfg)
    if inst.get("status") != "running":
        fail(
            f"{inst.get('ident')} is {inst.get('status')}; Jupyter needs a "
            "running instance (moark start ...)",
            2,
        )
    token = jupyter_token(client, ns, inst)
    base = jupyter_base_checked(inst)
    jlab.set_target(base, token)
    return inst, base, token


def jupyter_base_checked(inst):
    from moark_util import jupyter_base

    try:
        return jupyter_base(inst)
    except ValueError as exc:
        fail(str(exc), 1)
    return ""
