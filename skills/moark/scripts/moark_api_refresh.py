"""Read-only API contract probe and drift checker.

Records only endpoint shapes (types, field names, counts) — never values,
cookies, tokens or instance identifiers. Use ``moark api-refresh --write`` to
refresh the committed baseline and ``moark api-refresh`` to compare live
responses against it.
"""
import datetime
import json
import os
import sys
import urllib.parse

from moark_api import Client, MoarkError, build_client, namespace_of

BASELINE = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "references", "api-contract.json"
))
SCHEMA_VERSION = "1.0"

# Every probe is GET-only. Expected fields are the stable subset the CLI relies
# on; extra fields are reported but do not fail the check.
ENDPOINTS = [
    {"name": "userinfo", "auth": "cookie", "path": "/userinfo",
     "expected_fields": ["username", "name", "namespace_path"]},
    {"name": "instances", "auth": "cookie", "path": "/market/{ns}/instances",
     "expected_fields": ["id", "ident", "status", "gpu_model", "gpu_num"]},
    {"name": "claw_url", "auth": "cookie",
     "path": "/market/{ns}/instances/claw-url", "expected_fields": []},
    {"name": "gpus", "auth": "cookie", "path": "/market/gpus",
     "expected_fields": []},
    {"name": "machines_gpus", "auth": "cookie", "path": "/market/machines/gpus",
     "expected_fields": []},
    {"name": "products", "auth": "cookie", "path": "/market/products",
     "expected_fields": []},
    {"name": "vendors", "auth": "cookie", "path": "/market/vendors",
     "expected_fields": []},
    {"name": "zones", "auth": "cookie", "path": "/market/zones",
     "expected_fields": []},
    {"name": "tags_billing", "auth": "cookie",
     "path": "/tags?category_slugs=billing-unit", "expected_fields": []},
    {"name": "tags_service", "auth": "cookie",
     "path": "/tags?category_slugs=serverless-service", "expected_fields": []},
    {"name": "tokens", "auth": "cookie", "path": "/{ns}/tokens",
     "expected_fields": []},
    {"name": "wallet", "auth": "cookie", "path": "/{ns}/wallet", "base": "pay",
     "expected_fields": []},
    {"name": "asset_overview", "auth": "cookie",
     "path": "/{ns}/asset-overview", "base": "pay", "expected_fields": []},
    {"name": "credit", "auth": "cookie", "path": "/{ns}/credit", "base": "pay",
     "expected_fields": []},
    {"name": "orders", "auth": "cookie", "path": "/{ns}/orders", "base": "pay",
     "expected_fields": []},
    {"name": "usage_summary", "auth": "cookie",
     "path": "/{ns}/inference-log/operation-summary",
     "query": {"from_date": "{from_date}", "to_date": "{to_date}"},
     "expected_fields": []},
    {"name": "usage_operations", "auth": "cookie",
     "path": "/{ns}/inference-log/operation-stats",
     "query": {"from_date": "{from_date}", "to_date": "{to_date}"},
     "expected_fields": []},
    {"name": "inference_logs", "auth": "cookie", "path": "/{ns}/inference-logs",
     "query": {"from_date": "{from_date}", "to_date": "{to_date}",
               "page": 1, "size": 1},
     "expected_fields": []},
    {"name": "openapi_instances", "auth": "token",
     "path": "/compute/instances",
     "expected_fields": ["id", "status", "gpu_model", "gpu_num",
                         "billing_type", "ssh_props"]},
]


def pay_base_for(base):
    base = (base or "https://moark.com/api/base").rstrip("/")
    if base.endswith("/base"):
        return base[:-4] + "pay"
    parts = urllib.parse.urlsplit(base)
    return f"{parts.scheme}://{parts.netloc}/api/pay"


def date_window(days=30):
    today = datetime.date.today()
    return {
        "from_date": (today - datetime.timedelta(days=days)).isoformat(),
        "to_date": today.isoformat(),
    }


def blank_baseline():
    return {
        "schema_version": SCHEMA_VERSION,
        "endpoints": [
            {
                "name": ep["name"],
                "auth": ep["auth"],
                "path": ep["path"],
                "expected_fields": list(ep.get("expected_fields", [])),
            }
            for ep in ENDPOINTS
        ],
    }


def load_baseline(path=BASELINE):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return blank_baseline()
    except (OSError, ValueError) as exc:
        raise MoarkError(f"cannot read API baseline {path}: {exc}", 2)
    if not isinstance(data, dict) or not isinstance(data.get("endpoints"), list):
        raise MoarkError(f"invalid API baseline: {path}", 2)
    return data


def write_baseline(path=BASELINE):
    data = blank_baseline()
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)
    return data


def shape_of(value):
    if isinstance(value, list):
        fields = set()
        for item in value[:10]:
            if isinstance(item, dict):
                fields.update(str(key) for key in item.keys())
        return {
            "type": "list",
            "count": len(value),
            "fields": sorted(fields),
        }
    if isinstance(value, dict):
        return {
            "type": "object",
            "count": 1,
            "fields": sorted(str(key) for key in value.keys()),
        }
    return {"type": type(value).__name__, "count": 1, "fields": []}


def _probe_client(endpoint, client, ns):
    if endpoint.get("base") == "pay":
        return Client(client.cookie, pay_base_for(client.base),
                      timeout=client.timeout, namespace=ns)
    return client


def _format_path(endpoint, ns):
    return endpoint["path"].replace("{ns}", urllib.parse.quote(ns or "", safe=""))


def _format_query(endpoint, dates):
    query = endpoint.get("query")
    if not query:
        return None
    return {
        key: value.format(**dates) if isinstance(value, str) else value
        for key, value in query.items()
    }


def probe_endpoint(endpoint, client, ns, dates=None):
    dates = dates or date_window()
    record = {
        "name": endpoint["name"],
        "auth": endpoint["auth"],
        "path": _format_path(endpoint, ns),
        "status": "skipped",
        "shape": {"type": "unknown", "count": 0, "fields": []},
        "error": None,
    }
    if endpoint["auth"] == "cookie" and not getattr(client, "cookie", None):
        record["error"] = "no dashboard session cookie configured"
        return record
    if endpoint["auth"] == "token" and not getattr(client, "token", None):
        record["error"] = "no OpenAPI access token configured"
        return record
    if "{ns}" in endpoint["path"] and not ns:
        record["error"] = "namespace could not be determined"
        return record
    target = _probe_client(endpoint, client, ns)
    try:
        if endpoint["auth"] == "token":
            data = target.openapi_request("GET", record["path"],
                                          query=_format_query(endpoint, dates))
        else:
            data = target.request("GET", record["path"],
                                  query=_format_query(endpoint, dates))
        record["shape"] = shape_of(data)
        record["status"] = "ok"
    except (MoarkError, SystemExit) as exc:
        message = str(exc).strip().splitlines()[0] if str(exc) else "request failed"
        record["status"] = "failed"
        record["error"] = message[:300]
    return record


def build_report(client, ns, dates=None):
    dates = dates or date_window()
    records = [probe_endpoint(ep, client, ns, dates) for ep in ENDPOINTS]
    auth_parts = []
    if getattr(client, "cookie", None):
        auth_parts.append("cookie")
    if getattr(client, "token", None):
        auth_parts.append("access-token")
    return {
        "schema_version": SCHEMA_VERSION,
        "auth": "+".join(auth_parts) or "none",
        "namespace_set": bool(ns),
        "window": dates,
        "endpoints": records,
    }


def compare(report, baseline):
    expected = {item["name"]: item for item in baseline.get("endpoints", [])
                if isinstance(item, dict) and item.get("name")}
    observed = {item["name"]: item for item in report.get("endpoints", [])
                if isinstance(item, dict) and item.get("name")}
    drift = []
    for name in sorted(set(expected) | set(observed)):
        if name not in expected:
            drift.append({"name": name, "type": "new_endpoint", "status": "info"})
            continue
        if name not in observed:
            drift.append({"name": name, "type": "missing_endpoint", "status": "error"})
            continue
        item = observed[name]
        if item.get("status") == "skipped":
            drift.append({"name": name, "type": "skipped", "status": "info"})
            continue
        if item.get("status") != "ok":
            drift.append({"name": name, "type": "probe_failed", "status": "error",
                          "detail": item.get("error")})
            continue
        wanted = expected[name].get("expected_fields") or []
        fields = set(item.get("shape", {}).get("fields") or [])
        missing = [field for field in wanted if field not in fields]
        if missing:
            drift.append({"name": name, "type": "missing_fields", "status": "error",
                          "fields": missing})
    return {
        "ok": not any(item["status"] == "error" for item in drift),
        "drift": drift,
        "checked": len(observed),
    }


def render_text(report, drift=None):
    print(f"auth      : {report.get('auth')}")
    print(f"namespace : {'set' if report.get('namespace_set') else '-'}")
    print(f"window    : {report.get('window', {}).get('from_date')} -> "
          f"{report.get('window', {}).get('to_date')}")
    for item in report.get("endpoints", []):
        shape = item.get("shape", {})
        print(f"{item.get('name', '?'):20} {item.get('status', '?'):8} "
              f"{shape.get('type', '-')} fields={len(shape.get('fields') or [])}")
        if item.get("error"):
            print(f"  {item['error']}")
    if drift is not None:
        for item in drift.get("drift", []):
            print(f"drift {item['status']:5} {item['name']}: {item['type']}")


def cmd_api_refresh(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    write = bool(getattr(args, "write", False))
    if write:
        baseline = write_baseline()
        if getattr(args, "json", False):
            print(json.dumps(baseline, ensure_ascii=False, indent=2))
        else:
            print(f"wrote API baseline to {BASELINE}")
        return baseline
    report = build_report(client, ns)
    baseline = load_baseline()
    drift = compare(report, baseline)
    if getattr(args, "json", False):
        print(json.dumps({"report": report, "drift": drift},
                         ensure_ascii=False, indent=2))
    else:
        render_text(report, drift)
    if not drift["ok"]:
        raise MoarkError("API contract drift detected; run `moark api-refresh --write` "
                         "after reviewing the report", 2)
    return {"report": report, "drift": drift}
