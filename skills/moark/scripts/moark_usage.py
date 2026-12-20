"""Inference usage statistics for the moark dashboard."""
import json

from moark_api import build_client, fail, namespace_of
from moark_util import date_range, fit, fmt_cost, fmt_ms, pad

SUMARY_COLUMNS = [
    ("MODEL", 26, False), ("API", 15, False), ("CALS", 7, True),
    ("INPUT", 9, True), ("OUTPUT", 9, True), ("CACHE-HIT", 10, True),
    ("COST", 10, True),
]
OPERATION_COLUMNS = [
    ("OPER", 6, True), ("API", 22, False), ("MODEL", 24, False),
    ("TOTEL", 7, True), ("SUXX", 6, True), ("FAIL", 6, True),
    ("BYTES", 9, True), ("TOOK", 8, True), ("FREE", 6, True), ("PAID", 6, True),
]
DAILY_COLUMNS = [
    ("DATE", 12, False), ("OPER", 6, True), ("API", 22, False),
    ("MODEL", 24, False), ("TOTEL", 6, True), ("SUXX", 5, True),
    ("FAIL", 5, True), ("AVRG", 8, True), ("BYTES", 8, True),
]
SORT_KEYS = {
    "calls": "call_count", "input": "input_tokens",
    "output": "output_tokens", "cache": "cache_hit_tokens",
    "cost": "total_cost", "name": "model_name",
}


def _generic(value):
    return "" if value is None else str(value)


def _num(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _int(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def parse_range(args, default_days):
    try:
        return date_range(getattr(args, "from", None), getattr(args, "to", None),
                          getattr(args, "days", default_days))
    except (TypeError, ValueError) as exc:
        fail(str(exc), 1)
    return "", ""


def fetch_summary(client, ns, from_date, to_date, member=None):
    query = {"from_date": from_date, "to_date": to_date}
    if member:
        query["member"] = int(member)
    data = client.request("GET", f"/{ns}/inference-log/operation-summary",
                          query=query)
    return data if isinstance(data, list) else (data or {}).get("items") or []


def fetch_operation_stats(client, ns, from_date, to_date, member=None):
    query = {"from_date": from_date, "to_date": to_date}
    if member:
        query["member"] = int(member)
    data = client.request("GET", f"/{ns}/inference-log/operation-stats",
                          query=query)
    return data if isinstance(data, list) else (data or {}).get("items") or []


def model_name_of(row):
    info = row.get("model_info") or {}
    return info.get("name") or row.get("service_name") or "-"


def model_id_of(row):
    info = row.get("model_info") or {}
    return info.get("id")


def filter_operation_stats(rows, operation=None, model=None):
    out = []
    op_ref = str(operation).strip() if operation else ""
    model_ref = str(model).strip() if model else ""
    for row in rows or []:
        op_id = str(row.get("operation_id") or "")
        api = str(row.get("service_operation_name") or "")
        service = str(row.get("service_name") or model_name_of(row))
        if op_ref:
            if op_ref.isdigit():
                if op_id != op_ref:
                    continue
            elif op_ref.lower() not in f"{op_id} {api} {service}".lower():
                continue
        if model_ref:
            mid = str(model_id_of(row) or "")
            if model_ref.isdigit():
                if mid != model_ref:
                    continue
            elif model_ref.lower() not in f"{mid} {service}".lower():
                continue
        out.append(row)
    return out


def flatten_daily(rows):
    entries = []
    for row in rows or []:
        model = model_name_of(row)
        for day in row.get("daily_stats") or []:
            entry = {
                "date": day.get("date_as_string") or fmt_ms(day.get("date"))[:10],
                "operation_id": row.get("operation_id"),
                "service_operation_name": row.get("service_operation_name"),
                "service_name": row.get("service_name"),
                "model_info": row.get("model_info"),
                "model_name": model,
                "timestamp": day.get("date"),
            }
            for key in ("total", "success", "failed", "bytes", "took", "free", "paid"):
                entry[key] = day.get(key)
            entries.append(entry)
    entries.sort(key=lambda e: (e.get("date") or "", e.get("operation_id") or 0))
    return entries[::-1]


def sort_summary(rows, sort_key):
    field = SORT_KEYS.get(sort_key or "cost", "total_cost")
    rows = list(rows or [])
    if field == "model_name":
        rows.sort(key=lambda r: str(r.get(field) or ""))
    else:
        rows.sort(key=lambda r: -_num(r.get(field)))
    return rows


def _print_table(columns, lines):
    print("  ".join(pad(name, width, right) for name, width, right in columns).rstrip())
    for values in lines:
        print("  ".join(
            pad(value, width, right)
            for value, (_, width, right) in zip(values, columns)
        ).rstrip())


def render_summary(rows):
    lines = []
    total_calls = total_in = total_out = total_cache = 0
    total_cost = 0.0
    for row in rows:
        calls = _int(row.get("call_count"))
        inp = _int(row.get("input_tokens"))
        out = _int(row.get("output_tokens"))
        cache = _int(row.get("cache_hit_tokens"))
        cost = _num(row.get("total_cost"))
        total_calls += calls
        total_in += inp
        total_out += out
        total_cache += cache
        total_cost += cost
        lines.append([
            fit(_generic(row.get("model_name") or "-"), 26),
            fit(_generic(row.get("api_type") or "-"), 15),
            str(calls), str(inp), str(out), str(cache),
            fmt_cost(cost),
        ])
    _print_table(SUMARY_COLUMNS, lines)
    print("  ".join(pad(v, w, r) for v, (_, w, r) in zip(
        ["TOTAL", "", str(total_calls), str(total_in), str(total_out),
         str(total_cache), fmt_cost(total_cost)], SUMARY_COLUMNS
    )).rstrip())


def render_operations(rows):
    lines = []
    for row in rows:
        lines.append([
            str(row.get("operation_id") or "-"),
            fit(_generic(row.get("service_operation_name") or "-"), 22),
            fit(model_name_of(row), 24),
            str(_int(row.get("total"))),
            str(_int(row.get("success"))),
            str(_int(row.get("failed"))),
            str(_int(row.get("bytes"))),
            str(_int(row.get("took"))),
            str(_int(row.get("free"))),
            str(_int(row.get("paid"))),
        ])
    _print_table(OPERATION_COLUMNS, lines)


def render_daily(entries, rows_count):
    lines = []
    for entry in entries:
        total = _int(entry.get("total"))
        took = _int(entry.get("took"))
        avg = "-" if total <= 0 else str(int(round(took / total)))
        lines.append([
            _generic(entry.get("date") or "-")[:12],
            str(entry.get("operation_id") or "-"),
            fit(_generic(entry.get("service_operation_name") or "-"), 22),
            fit(_generic(entry.get("model_name") or "-"), 24),
            str(total), str(_int(entry.get("success"))),
            str(_int(entry.get("failed"))), avg, str(_int(entry.get("bytes"))),
        ])
    _print_table(DAILY_COLUMNS, lines)
    if rows_count:
        print(f"{len(entries)} day rows from {rows_count} operation(s)")


def cmd_usage(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    action = (getattr(args, "usage_cmd", None) or "summary").lower()
    if action in ("ops", "by-operation", "stats"):
        action = "operations"
    if action in ("total", "overview"):
        action = "summary"
    from_date, to_date = parse_range(args, 30)
    member = getattr(args, "member", None)
    if member is not None:
        try:
            member = int(member)
        except (TypeError, ValueError):
            fail("--member must be an integer user id", 1)

    if action == "summary":
        rows = sort_summary(
            fetch_summary(client, ns, from_date, to_date, member),
            getattr(args, "sort", "cost"),
        )
        if getattr(args, "json", False):
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return
        if not rows:
            print(f"no usage between {from_date} and {to_date}")
            return
        print(f"usage {from_date} .. {to_date}")
        render_summary(rows)
        return

    if action in ("operations", "daily"):
        rows = filter_operation_stats(
            fetch_operation_stats(client, ns, from_date, to_date, member),
            operation=getattr(args, "operation", None),
            model=getattr(args, "model", None),
        )
        if action == "operations":
            rows.sort(key=lambda r: -_int(r.get("total")))
            if getattr(args, "json", False):
                print(json.dumps(rows, ensure_ascii=False, indent=2))
                return
            if not rows:
                print(f"no operations between {from_date} and {to_date}")
                return
            print(f"operations {from_date} .. {to_date}")
            render_operations(rows)
            return
        entries = flatten_daily(rows)
        if getattr(args, "json", False):
            print(json.dumps(entries, ensure_ascii=False, indent=2))
            return
        if not entries:
            print(f"no daily usage between {from_date} and {to_date}")
            return
        print(f"daily usage {from_date} .. {to_date}")
        render_daily(entries, len(rows))
        return

    fail(f"unknown usage action: {action} (use summary/operations/daily)", 1)
