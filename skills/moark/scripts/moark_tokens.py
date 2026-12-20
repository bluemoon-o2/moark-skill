"""API access-token management for the moark dashboard."""
import json
import sys
from datetime import datetime, timezone

from moark_api import build_client, fail, namespace_of
from moark_util import disp_width, fit, fmt_ms, pad

CHARGE_TYPES = {0: "package", 1: "coupon", 2: "balance", 4: "subscription"}
CHARGE_IDS = {name: num for num, name in CHARGE_TYPES.items()}
ACCESS_CHARGE_TYPES = [0, 1, 2, 4]
APP_CHARGE_TYPES = [0]
BILLING_PREFS = ("TOKEN_FIRST", "PER_CALL_FIRST")


# --------------------------------------------------------------- parsing ---
def parse_charge_types(raw, token_type="access"):
    if raw is None or str(raw).strip() == "":
        return list(APP_CHARGE_TYPES if token_type == "app" else ACCESS_CHARGE_TYPES)
    out = []
    for part in str(raw).replace(",", " ").split():
        key = part.strip().lower()
        try:
            num = int(key)
        except ValueError:
            if key not in CHARGE_IDS:
                fail(f"unknown charge type '{part}' "
                     "(use package/coupon/balance/subscription or 0/1/2/4)", 1)
            num = CHARGE_IDS[key]
        if num not in CHARGE_TYPES:
            fail(f"unknown charge type '{part}' "
                 "(use 0=package, 1=coupon, 2=balance, 4=subscription)", 1)
        if num not in out:
            out.append(num)
    if not out:
        fail("charge types cannot be empty", 1)
    return sorted(out)


def charge_types_text(values):
    if not values:
        return "-"
    return ",".join(CHARGE_TYPES.get(v, str(v)) for v in values)


def normalize_quota_limit(raw):
    if raw is None:
        return None
    text = str(raw).strip()
    if text == "" or text.lower() in ("none", "null", "never", "unlimited", "nolimit"):
        return None
    try:
        num = float(text)
    except ValueError:
        fail(f"invalid quota limit: {raw}", 1)
    if num < 0:
        fail("quota limit cannot be negative", 1)
    if num == 0:
        return None
    return int(num) if num.is_integer() else num


def parse_expiry(raw):
    """Parse YYYY-MM-DD / ISO datetime into an ISO-8601 UTC string."""
    if raw is None:
        return None
    text = str(raw).strip()
    if text == "" or text.lower() in ("never", "none", "null"):
        return None
    try:
        if len(text) == 10:
            when = datetime.strptime(text, "%Y-%m-%d")
            if when.strftime("%Y-%m-%d") != text:
                raise ValueError(text)
            # End of the named day in UTC, sent as an ISO string (the API
            # converts it to milliseconds server-side).
            return text + "T23:59:59Z"
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.astimezone()
    except ValueError:
        fail(f"invalid expiry '{raw}' (use YYYY-MM-DD or ISO datetime)", 1)
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_id_list(raw):
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        parts = str(raw).replace(",", " ").split()
    out = []
    for part in parts:
        text = str(part).strip()
        if not text:
            continue
        try:
            num = int(text)
        except ValueError:
            fail(f"invalid id '{part}' (expected integer)", 1)
        if num not in out:
            out.append(num)
    return out


def parse_str_list(raw):
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        parts = str(raw).replace(",", " ").split()
    out = []
    for part in parts:
        text = str(part).strip()
        if text and text not in out:
            out.append(text)
    return out


def parse_ip_whitelist(raw):
    """The token API stores IP/CIDR rules as objects, not bare strings."""
    entries = parse_str_list(raw)
    if entries is None:
        return None
    out = []
    for entry in entries:
        cidr, _sep, remark = entry.partition("=")
        out.append({"cidr": cidr.strip(), "remark": remark.strip() or "moark-cli"})
    return out


# --------------------------------------------------------------- fetching ---
def fetch_tokens(client, ns, token_type=None):
    query = {"type": token_type} if token_type and token_type != "all" else None
    data = client.request("GET", f"/{ns}/tokens", query=query)
    if isinstance(data, dict):
        data = data.get("items") or []
    return data if isinstance(data, list) else []


def get_token(client, ns, token_id):
    return client.request("GET", f"/{ns}/tokens/{token_id}")


def resolve_token(client, ns, ref, tokens=None):
    text = str(ref).strip()
    if text.isdigit():
        return get_token(client, ns, int(text))
    pool = tokens if tokens is not None else fetch_tokens(client, ns)
    exact = [t for t in pool if str(t.get("name")) == text]
    matches = exact or [t for t in pool if text.lower() in str(t.get("name", "")).lower()]
    if not matches:
        fail(f"token not found: {ref}", 1)
    if len(matches) > 1:
        names = ", ".join(f"{t.get('id')}:{t.get('name')}" for t in matches)
        fail(f"ambiguous token '{ref}': {names}", 1)
    token = matches[0]
    if token.get("id") is not None and token.get("token", "").find("*") >= 0:
        return get_token(client, ns, token["id"])
    return token


def create_token(client, ns, body):
    return client.request("POST", f"/{ns}/tokens", body=body)


def update_token(client, ns, body):
    return client.request("PATCH", f"/{ns}/tokens", body=body)


def delete_token(client, ns, token_id):
    return client.request("DELETE", f"/{ns}/tokens", query={"id": token_id})


# ---------------------------------------------------------------- display ---
def _render_tokens(tokens):
    columns = [
        ("ID", 8, True), ("NAME", 22, False), ("TYPE", 6, False),
        ("SCENARIO", 8, False), ("PERM", 5, False), ("EXPIRES", 16, False),
        ("CREATED", 16, False), ("KEY", 40, False),
    ]
    print("  ".join(pad(n, w, r) for n, w, r in columns).rstrip())
    for token in tokens:
        values = [
            str(token.get("id") or "-"),
            fit(token.get("name") or "-", 22),
            str(token.get("type") or "-"),
            str(token.get("usage_scenario") or "-"),
            str(token.get("perm") or "-"),
            fmt_ms(token.get("expired_at")),
            fmt_ms(token.get("created_at")),
            str(token.get("token") or "-"),
        ]
        print("  ".join(
            pad(v, w, r) for v, (_, w, r) in zip(values, columns)
        ).rstrip())


def _render_token(token):
    rows = [
        ("id", token.get("id")),
        ("name", token.get("name")),
        ("type", token.get("type")),
        ("token", token.get("token")),
        ("status", "active" if token.get("status") == 1 else token.get("status")),
        ("perm", token.get("perm")),
        ("usage_scenario", token.get("usage_scenario")),
        ("billing_preference", token.get("billing_preference")),
        ("charge_types", charge_types_text(token.get("charge_types"))),
        ("resources_grant_type", token.get("resources_grant_type")),
        ("resources", ", ".join(str(r) for r in token.get("resources") or []) or "-"),
        ("quota_limit", token.get("quota_limit")
         if token.get("quota_limit") is not None else "unlimited"),
        ("quota_cycle", token.get("quota_cycle") or "none"),
        ("current_used_amount", token.get("current_used_amount", 0)),
        ("cumulative_usage", token.get("cumulative_usage", 0)),
        ("expired_at", fmt_ms(token.get("expired_at"))),
        ("auto_sync_new_resources", token.get("auto_sync_new_resources")),
        ("ip_whitelist_status", token.get("ip_whitelist_status")),
        ("ip_whitelist", ", ".join(str(x) for x in token.get("ip_whitelist") or []) or "-"),
        ("model_whitelist_status", token.get("model_whitelist_status")),
        ("model_whitelist", ", ".join(str(x) for x in token.get("model_whitelist") or []) or "-"),
        ("created_at", fmt_ms(token.get("created_at"))),
        ("updated_at", fmt_ms(token.get("updated_at"))),
    ]
    if token.get("app_id"):
        rows.append(("app_id", token.get("app_id")))
    width = max(disp_width(label) for label, _ in rows)
    for label, value in rows:
        print(f"{pad(label, width)}  {'' if value is None else value}")


# --------------------------------------------------------------- commands ---
def cmd_tokens(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    action = (getattr(args, "tokens_cmd", None) or "list").lower()
    if action == "ls":
        action = "list"
    refs = getattr(args, "token_ref", None) or []
    if not isinstance(refs, (list, tuple)):
        refs = [refs]
    pos = list(refs)

    if action == "list":
        if pos:
            fail("tokens list takes no positional arguments", 1)
        token_type = getattr(args, "type", None)
        tokens = fetch_tokens(client, ns, token_type)
        if getattr(args, "json", False):
            print(json.dumps(tokens, ensure_ascii=False, indent=2))
            return
        if not tokens:
            print("no tokens")
            return
        _render_tokens(tokens)
        return

    if action == "show":
        if len(pos) != 1:
            fail("usage: moark tokens show <id|name>", 1)
        token = resolve_token(client, ns, pos[0])
        if getattr(args, "json", False):
            print(json.dumps(token, ensure_ascii=False, indent=2))
        else:
            _render_token(token)
        return

    if action == "create":
        name = pos[0] if pos else getattr(args, "name", None)
        if not name:
            fail("usage: moark tokens create <name> [options]", 1)
        if len(pos) > 1:
            fail("usage: moark tokens create <name> [options]", 1)
        token_type = getattr(args, "type", None) or "access"
        if token_type not in ("access", "app"):
            fail("--type for create must be access or app", 1)
        charge_types = parse_charge_types(getattr(args, "charge_types", None), token_type)
        quota = normalize_quota_limit(getattr(args, "quota_limit", None))
        resources = parse_id_list(getattr(args, "resources", None)) or []
        payload = {
            "name": name,
            "type": token_type,
            "resources": resources,
            "auto_sync_new_resources": not getattr(args, "no_auto_sync", False),
            "resources_grant_type": "partial" if (resources or 0 in charge_types) else "all",
            "charge_types": charge_types,
            "billing_preference": (getattr(args, "billing_preference", None)
                                   or "TOKEN_FIRST"),
            "quota_limit": quota,
            "quota_cycle": "none" if quota is None else (getattr(args, "quota_cycle", None) or "none"),
        }
        if getattr(args, "expires", None) is not None:
            payload["expired_at"] = parse_expiry(args.expires)
        if getattr(args, "ip_whitelist", None) is not None:
            ips = parse_ip_whitelist(args.ip_whitelist) or []
            payload["ip_whitelist_status"] = "enabled" if ips else "disabled"
            payload["ip_whitelist"] = ips
        if getattr(args, "model_whitelist", None) is not None:
            models = parse_id_list(args.model_whitelist) or []
            payload["model_whitelist_status"] = "enabled" if models else "disabled"
            payload["model_whitelist"] = models
        data = create_token(client, ns, payload)
        if getattr(args, "json", False):
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"created token #{data.get('id')} ({data.get('name')})")
        print(f"token: {data.get('token')}")
        return

    if action == "update":
        if len(pos) != 1:
            fail("usage: moark tokens update <id|name> [options]", 1)
        token = resolve_token(client, ns, pos[0])
        token_id = token.get("id")
        body = {"id": token_id}
        changed = False

        if getattr(args, "name", None) is not None:
            body["name"] = args.name
            changed = True
        if getattr(args, "billing_preference", None) is not None:
            body["billing_preference"] = args.billing_preference
            changed = True
        if getattr(args, "charge_types", None) is not None:
            body["charge_types"] = parse_charge_types(
                args.charge_types, token.get("type") or "access"
            )
            changed = True
        if getattr(args, "resources", None) is not None:
            resources = parse_id_list(args.resources) or []
            body["resources"] = resources
            body["resources_grant_type"] = "partial" if resources else "all"
            changed = True
        if getattr(args, "quota_limit", None) is not None:
            quota = normalize_quota_limit(args.quota_limit)
            body["quota_limit"] = quota
            body["quota_cycle"] = (
                "none" if quota is None
                else (getattr(args, "quota_cycle", None) or token.get("quota_cycle") or "none")
            )
            changed = True
        elif getattr(args, "quota_cycle", None) is not None:
            body["quota_cycle"] = args.quota_cycle
            changed = True
        if getattr(args, "expires", None) is not None:
            body["expired_at"] = parse_expiry(args.expires)
            changed = True
        if getattr(args, "ip_whitelist", None) is not None:
            ips = parse_ip_whitelist(args.ip_whitelist) or []
            body["ip_whitelist_status"] = "enabled" if ips else "disabled"
            body["ip_whitelist"] = ips
            changed = True
        if getattr(args, "model_whitelist", None) is not None:
            models = parse_id_list(args.model_whitelist) or []
            body["model_whitelist_status"] = "enabled" if models else "disabled"
            body["model_whitelist"] = models
            changed = True
        if getattr(args, "auto_sync", False) and getattr(args, "no_auto_sync", False):
            fail("use either --auto-sync or --no-auto-sync", 1)
        if getattr(args, "auto_sync", False):
            body["auto_sync_new_resources"] = True
            changed = True
        if getattr(args, "no_auto_sync", False):
            body["auto_sync_new_resources"] = False
            changed = True
        if not changed:
            fail("tokens update: nothing to change "
                 "(use --name, --quota-limit, --expires, --charge-types, ...)", 1)
        data = update_token(client, ns, body)
        if getattr(args, "json", False):
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"updated token #{data.get('id')} ({data.get('name')})")
        return

    if action in ("delete", "rm"):
        if not pos:
            fail("usage: moark tokens delete <id|name> [...] [-y]", 1)
        tokens = [resolve_token(client, ns, ref) for ref in pos]
        if not getattr(args, "yes", False):
            if not sys.stdin.isatty():
                fail("refusing to delete without --yes (stdin is not a TTY)", 1)
            labels = ", ".join(f"#{t.get('id')} ({t.get('name')})" for t in tokens)
            print(f"Delete token(s): {labels}")
            if input("Type DELETE to confirm: ").strip() != "DELETE":
                fail("confirmation did not match; aborted", 1)
        results = []
        for token in tokens:
            result = delete_token(client, ns, token["id"])
            results.append({"id": token["id"], "name": token.get("name"), "deleted": result})
            if not getattr(args, "json", False):
                print(f"deleted token #{token['id']} ({token.get('name')})")
        if getattr(args, "json", False):
            print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    fail(f"unknown tokens action: {action} "
         "(use list/show/create/update/delete)", 1)
