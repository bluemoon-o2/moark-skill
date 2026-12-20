"""Inference request log listing for the moark dashboard."""
import json

from moark_api import Client, build_client, fail, namespace_of
from moark_market import pay_base_for
from moark_tokens import fetch_tokens
from moark_usage import parse_range
from moark_util import fit, fmt_cost, fmt_ms, pad

LOG_COLUMNS = [
    ("TIME", 16, False), ("TRACE", 8, False), ("TOKEN", 6, True),
    ("MODEL", 20, False), ("API", 14, False), ("CODE", 4, True),
    ("DUR", 7, True), ("TTFT", 7, True), ("BYTES", 8, True),
    ("TOKENS", 9, True), ("PRICE", 8, True),
]


def _generic(value):
    return "" if value is None else str(value)


def _flatten_refs(raw):
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        source = list(raw)
    else:
        source = [raw]
    out = []
    for item in source:
        for part in str(item).split(","):
            text = part.strip()
            if text:
                out.append(text)
    return out


def parse_status(raw):
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text in ("", "all", "any"):
        return None
    if text in ("success", "sucess", "ok", "1"):
        return 1
    if text in ("failed", "fail", "error", "0", "2"):
        # The log query expects the stored status: 0 = failed, 1 = success.
        return 0
    fail(f"invalid --status '{raw}' (use success/failed/1/2/all)", 1)
    return None


def fetch_operation_catalog(pay, ns):
    data = pay.request("GET", f"/{ns}/users/me/service/operations")
    if isinstance(data, list):
        return data
    return (data or {}).get("items") or []


def resolve_model_ref(pay, ns, raw):
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    catalog = fetch_operation_catalog(pay, ns)
    seen = {}
    for entry in catalog:
        svc = entry.get("service") or {}
        info = svc.get("model_info") or {}
        model_id = svc.get("model") or info.get("id")
        name = info.get("name") or svc.get("name") or svc.get("ident") or ""
        ident = svc.get("ident") or name
        if model_id is not None and model_id not in seen:
            seen[model_id] = {"id": model_id, "name": name, "ident": ident}
    models = list(seen.values())
    lower = text.lower()
    exact = [m for m in models
             if str(m["name"]).lower() == lower or str(m["ident"]).lower() == lower]
    matches = exact or [m for m in models
                        if lower in str(m["name"]).lower()
                        or lower in str(m["ident"]).lower()]
    if not matches:
        fail(f"model not found: {raw}", 1)
    if len(matches) > 1 and not exact:
        names = ", ".join(f"{m['name']} ({m['id']})" for m in matches)
        fail(f"ambiguous model '{raw}': {names}", 1)
    return matches[0]["id"]


def resolve_operation_refs(pay, ns, raw, model_id=None):
    parts = _flatten_refs(raw)
    if not parts:
        return None
    ids = []
    catalog = None
    for part in parts:
        if part.isdigit():
            if int(part) not in ids:
                ids.append(int(part))
            continue
        if catalog is None:
            catalog = fetch_operation_catalog(pay, ns)
        found = []
        lower = part.lower()
        for entry in catalog:
            svc = entry.get("service") or {}
            info = svc.get("model_info") or {}
            entry_model = svc.get("model") or info.get("id")
            if model_id is not None and entry_model is not None \
                    and int(entry_model) != int(model_id):
                continue
            for op in entry.get("operations") or []:
                name = op.get("name") or ""
                ident = op.get("ident") or ""
                if lower in str(name).lower() or lower in str(ident).lower():
                    if op.get("id") is not None and int(op["id"]) not in found:
                        found.append(int(op["id"]))
        if not found:
            fail(f"operation not found: {part}", 1)
        for op_id in found:
            if op_id not in ids:
                ids.append(op_id)
    return ids or None


def resolve_token_refs(client, ns, raw):
    parts = _flatten_refs(raw)
    if not parts:
        return None
    tokens = None
    ids = []
    for part in parts:
        if part.isdigit():
            if int(part) not in ids:
                ids.append(int(part))
            continue
        if tokens is None:
            tokens = fetch_tokens(client, ns)
        exact = [t for t in tokens if str(t.get("name")) == part]
        matches = exact or [t for t in tokens
                            if part.lower() in str(t.get("name", "")).lower()]
        if not matches:
            fail(f"token not found: {part}", 1)
        if len(matches) > 1 and not exact:
            names = ", ".join(f"{t.get('id')}:{t.get('name')}" for t in matches)
            fail(f"ambiguous token '{part}': {names}", 1)
        for token in matches:
            token_id = token.get("id")
            if token_id is not None and int(token_id) not in ids:
                ids.append(int(token_id))
    return ids or None


def build_query(client, args, ns):
    from_date, to_date = parse_range(args, 7)
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    if page < 1:
        fail("--page must be >= 1", 1)
    if size < 1:
        fail("--size must be >= 1", 1)
    query = {
        "from_date": from_date, "to_date": to_date,
        "page": page, "size": size,
    }
    model_ref = getattr(args, "model", None)
    operation_raw = getattr(args, "operation", None)
    token_raw = getattr(args, "token", None)
    pay = None
    if model_ref or (operation_raw and not all(
            p.isdigit() for p in _flatten_refs(operation_raw))):
        pay = Client(client.cookie, pay_base_for(client.base),
                     client.timeout, namespace=ns)
    if model_ref:
        query["model"] = resolve_model_ref(pay, ns, model_ref)
    operation_ids = resolve_operation_refs(
        pay, ns, operation_raw, query.get("model")
    ) if operation_raw else None
    if operation_ids:
        query["operation_ids"] = operation_ids
    token_ids = resolve_token_refs(client, ns, token_raw) if token_raw else None
    if token_ids:
        query["token"] = token_ids
    status = parse_status(getattr(args, "status", None))
    if status is not None:
        query["status"] = status
    service = getattr(args, "service", None)
    if service:
        query["service"] = service
    resource = getattr(args, "resource", None)
    if resource not in (None, ""):
        text = str(resource).strip()
        query["resource"] = int(text) if text.isdigit() else text
    return query, from_date, to_date


def filter_logs(items, creator=None):
    if creator in (None, ""):
        return items
    try:
        wanted = int(creator)
    except (TypeError, ValueError):
        fail("--creator must be an integer user id", 1)
    out = []
    for item in items or []:
        info = item.get("creator_info") or {}
        if item.get("account") == wanted or item.get("creator") == wanted \
                or info.get("id") == wanted:
            out.append(item)
    return out


def duration_text(value):
    if value is None:
        return "-"
    try:
        return f"{int(value)}ms"
    except (TypeError, ValueError):
        return str(value)


def render_logs(items, total, page, size, from_date, to_date):
    lines = []
    for item in items:
        info = item.get("model_info") or {}
        model = info.get("name") or item.get("service_name") or "-"
        api = item.get("service_operation_name") or item.get("type") or "-"
        prompt = item.get("prompt_tokens")
        if prompt is None:
            prompt = item.get("prompt_tokens", 0)
        completion = item.get("completion_tokens") or 0
        lines.append([
            fmt_ms(item.get("timestamp")),
            fit(_generic(item.get("trace_id") or "-"), 8),
            _generic(item.get("token") or "-"),
            fit(_generic(model), 20),
            fit(_generic(api), 14),
            _generic(item.get("code") if item.get("code") is not None else "-"),
            fit(duration_text(item.get("duration")), 7),
            fit(duration_text(item.get("ttft_ms")), 7),
            _generic(item.get("bytes") or 0),
            fit(f"{_generic(prompt or 0) or 0}/{completion}", 9),
            fmt_cost(item.get("price")),
        ])
    print("  ".join(pad(name, width, right)
                    for name, width, right in LOG_COLUMNS).rstrip())
    for values in lines:
        print("  ".join(
            pad(value, width, right)
            for value, (_, width, right) in zip(values, LOG_COLUMNS)
        ).rstrip())
    start = (page - 1) * size + 1 if items else 0
    end = start + len(items) - 1 if items else 0
    print(f"total {total}  showing {start}-{end}  {from_date} .. {to_date}")


def cmd_logs(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    query, from_date, to_date = build_query(client, args, ns)
    data = client.request("GET", f"/{ns}/inference-logs", query=query)
    if isinstance(data, dict):
        items = data.get("items") or []
        total = data.get("total")
        if total is None:
            total = len(items)
    else:
        items = data or []
        total = len(items)
        data = {"total": total, "items": items}
    creator = getattr(args, "creator", None)
    if creator in (None, ""):
        filtered = items
    else:
        filtered = filter_logs(items, creator)
        total = len(filtered) if total == len(items) else total
        data = {"total": total, "items": filtered}
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if not filtered:
        print(f"no logs between {from_date} and {to_date}")
        return
    render_logs(filtered, total, query["page"], query["size"], from_date, to_date)
