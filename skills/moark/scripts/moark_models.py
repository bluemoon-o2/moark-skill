"""Available inference models and pricing for the dashboard."""
import json
from collections import Counter

from moark_api import Client, MoarkError, build_client, namespace_of
from moark_market import pay_base_for
from moark_util import disp_width, pad

DEFAULT_LIMIT = 30

# billing-unit tag ids from the dashboard's /tags?category_slugs=billing-unit
DEFAULT_UNITS = {
    0: "次",
    1203: "页",
    1212: "条",
    1216: "百万Token",
    1227: "张",
    1261: "万字符",
    1264: "秒",
    1270: "图层",
}


# --------------------------------------------------------------- fetching ---
def fetch_services(pay, namespace, available_only=True, page_size=1000):
    query = {
        "type": "serverless",
        "status": 1,
        "size": page_size,
        "include_discount_details": "true",
    }
    if available_only:
        query["available_only"] = "true"
    data = pay.request("GET", f"/{namespace}/services", query=query)
    if isinstance(data, list):
        return data
    return data.get("items") or []


def fetch_categories(client):
    """Top-level serverless categories ordered like the dashboard tabs."""
    try:
        data = client.request(
            "GET", "/tags", query={"category_slugs": "serverless-service"}
        )
    except MoarkError:
        return []
    tags = []
    for group in data or []:
        for tag in group.get("tags") or []:
            if tag.get("id") is None or not tag.get("slug"):
                continue
            tags.append({
                "id": tag["id"],
                "slug": tag["slug"],
                "name": tag.get("name") or tag["slug"],
                "sort": tag.get("sort_order") or 0,
            })
    tags.sort(key=lambda t: (t["sort"], t["id"]))
    return tags


def fetch_units(client):
    units = dict(DEFAULT_UNITS)
    try:
        data = client.request(
            "GET", "/tags", query={"category_slugs": "billing-unit"}
        )
    except (MoarkError, TypeError, ValueError):
        return units
    for group in data or []:
        for tag in group.get("tags") or []:
            try:
                tag_id = int(tag.get("id"))
            except (TypeError, ValueError):
                continue
            if tag.get("name"):
                units[tag_id] = tag["name"]
    return units


# ----------------------------------------------------------------- pricing ---
def _fmt_num(value):
    num = float(value)
    if num == int(num):
        return str(int(num))
    return f"{num:.8f}".rstrip("0").rstrip(".")


def _range(lo, hi):
    lo, hi = float(lo or 0), float(hi or 0)
    if lo == hi:
        return _fmt_num(lo)
    return f"{_fmt_num(lo)}~{_fmt_num(hi)}"


def _discount_factor(service, summary):
    disc = service.get("discount_summary") or {}
    factor = summary.get("discount_factor")
    if disc.get("has_effective_discount"):
        factor = disc.get("minimum_effective_discount_factor", factor)
    try:
        factor = float(factor)
    except (TypeError, ValueError):
        return 1.0
    return factor if 0 < factor < 1 else 1.0


def price_info(service, units=None):
    """Summarize a service's billing into a kind plus display numbers."""
    units = units or DEFAULT_UNITS
    summary = service.get("operation_summary")
    if not summary or not summary.get("operation_count"):
        return {
            "kind": "none", "text": "-", "value": None,
            "unit": None, "discount_factor": 1.0,
        }
    min_in = summary.get("min_input_million_tokens_price") or 0
    max_in = summary.get("max_input_million_tokens_price") or 0
    min_out = summary.get("min_output_million_tokens_price") or 0
    max_out = summary.get("max_output_million_tokens_price") or 0
    min_call = summary.get("min_price") or 0
    max_call = summary.get("max_price") or 0
    factor = _discount_factor(service, summary)
    disc_text = ""
    if factor < 1:
        disc_text = f" ({_fmt_num(round(factor * 10, 4))}折)"

    if max_in > 0 or max_out > 0 or min_in > 0 or min_out > 0:
        parts = []
        key_price = None
        if max_in > 0 or min_in > 0:
            parts.append(f"入 ¥{_range(min_in, max_in)}")
            key_price = min_in if min_in > 0 else max_in
        if max_out > 0 or min_out > 0:
            parts.append(f"出 ¥{_range(min_out, max_out)}")
            if key_price is None:
                key_price = min_out if min_out > 0 else max_out
        unit = units.get(1216, "百万Token")
        return {
            "kind": "token",
            "text": " / ".join(parts) + f" /{unit}{disc_text}",
            "input": [float(min_in), float(max_in)],
            "output": [float(min_out), float(max_out)],
            "value": float(key_price or 0),
            "unit": unit,
            "discount_factor": factor,
        }

    min_call = float(min_call or 0)
    max_call = float(max_call or 0)
    if min_call <= 0 and max_call <= 0:
        return {
            "kind": "free", "text": "免费", "value": 0.0,
            "unit": None, "discount_factor": factor,
        }
    lo, hi = min_call * factor, max_call * factor
    tag_id = summary.get("unit_tag")
    try:
        tag_id = int(tag_id or 0)
    except (TypeError, ValueError):
        tag_id = 0
    unit = units.get(tag_id, "次")
    price_text = f"¥{_range(lo, hi)}/{unit}"
    return {
        "kind": "call",
        "text": price_text + disc_text,
        "value": float(lo),
        "unit": unit,
        "min_price": float(lo),
        "max_price": float(hi),
        "discount_factor": factor,
    }


# ------------------------------------------------------------------- rows ---
def category_of(service, categories):
    tag_ids = {t.get("id") for t in service.get("tags") or []}
    for cat in categories:
        if cat["id"] in tag_ids:
            return cat
    return None


def build_rows(services, categories, units=None):
    rows = []
    for service in services or []:
        summary = service.get("operation_summary") or {}
        cat = category_of(service, categories)
        provider = (service.get("props") or {}).get("owned_by") or "-"
        price = price_info(service, units)
        rows.append({
            "ident": service.get("ident") or service.get("name") or "?",
            "name": service.get("name") or service.get("ident") or "?",
            "provider": provider,
            "category": cat["name"] if cat else "-",
            "category_slug": cat["slug"] if cat else "",
            "price": price,
            "price_text": price["text"],
            "calls": int(service.get("total_calls") or 0),
            "created_at": service.get("created_at") or 0,
            "operation_count": int(summary.get("operation_count") or 0),
            "free_operation_count": int(summary.get("free_operation_count") or 0),
            "available": int(summary.get("operation_count") or 0) > 0,
            "discount_factor": price["discount_factor"],
            "tags": [
                t.get("slug") for t in service.get("tags") or [] if t.get("slug")
            ],
        })
    return rows


def filter_rows(rows, category=None, provider=None, search=None,
                include_unavailable=False):
    out = []
    cat_q = (category or "").strip().lower()
    provider_q = (provider or "").strip().lower()
    search_q = (search or "").strip().lower()
    for row in rows:
        if not include_unavailable and not row["available"]:
            continue
        if cat_q and cat_q not in row["category_slug"].lower() \
                and cat_q not in row["category"].lower():
            continue
        if provider_q and provider_q not in row["provider"].lower():
            continue
        if search_q:
            hay = " ".join((
                row["ident"], row["name"], row["provider"],
                row["category"], row["category_slug"],
            )).lower()
            if search_q not in hay:
                continue
        out.append(row)
    return out


def sort_rows(rows, order="calls"):
    rows = list(rows)

    def price_key(row):
        value = row["price"].get("value")
        return value if value is not None else float("inf")

    if order == "newest":
        rows.sort(key=lambda r: (-(r["created_at"] or 0), r["ident"].lower()))
    elif order == "price-low":
        rows.sort(key=lambda r: (price_key(r), -(r["calls"] or 0)))
    elif order == "price-high":
        rows.sort(key=lambda r: (-price_key(r), -(r["calls"] or 0)))
    elif order == "name":
        rows.sort(key=lambda r: r["ident"].lower())
    else:
        rows.sort(key=lambda r: (-(r["calls"] or 0), r["ident"].lower()))
    return rows


# ---------------------------------------------------------------- display ---
def _fit(text, width):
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


def _render_table(rows):
    columns = [
        ("MODEL", "ident", 34, False),
        ("PROVIDER", "provider", 18, False),
        ("CATEGORY", "category", 18, False),
        ("PRICE", "price_text", 44, False),
        ("CALLS", "calls", 11, True),
    ]
    widths = []
    for name, key, cap, _right in columns:
        width = disp_width(name)
        for row in rows:
            if key == "calls":
                value = f"{row['calls']:,}"
            else:
                value = str(row.get(key, "-"))
            width = max(width, disp_width(value))
        widths.append(min(width, cap))
    header = "  ".join(
        pad(name, width, right=False)
        for (name, _, _, _), width in zip(columns, widths)
    ).rstrip()
    print(header)
    for row in rows:
        values = []
        for (_, key, _, right), width in zip(columns, widths):
            if key == "calls":
                value = f"{row['calls']:,}"
            else:
                value = str(row.get(key, "-"))
            values.append(pad(_fit(value, width), width, right=right))
        print("  ".join(values).rstrip())


def _render_categories(rows, categories):
    counts = Counter(r["category_slug"] for r in rows)
    lines = []
    for cat in categories:
        count = counts.get(cat["slug"], 0)
        if count:
            lines.append((cat["name"], cat["slug"], count))
    if not lines:
        lines = [("(none)", "-", 0)]
    width_cat = max(disp_width("CATEGORY"), *(disp_width(n) for n, _, _ in lines))
    width_slug = max(disp_width("SLUG"), *(disp_width(s) for _, s, _ in lines))
    print("  ".join([
        pad("CATEGORY", width_cat),
        pad("SLUG", width_slug),
        pad("MODELS", 6, right=True),
    ]).rstrip())
    for name, slug, count in lines:
        print("  ".join([
            pad(name, width_cat),
            pad(slug, width_slug),
            pad(str(count), 6, right=True),
        ]).rstrip())


# ---------------------------------------------------------------- command ---
def cmd_models(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pay = Client(client.cookie, pay_base_for(client.base),
                 client.timeout, namespace=ns)
    categories = fetch_categories(client)
    units = fetch_units(client)
    include_unavailable = bool(getattr(args, "include_unavailable", False))
    services = fetch_services(pay, ns, available_only=not include_unavailable)
    rows = build_rows(services, categories, units)

    if getattr(args, "categories", False):
        if getattr(args, "json", False):
            counts = Counter(r["category_slug"] for r in rows
                             if r["available"] or include_unavailable)
            payload = [{
                "slug": cat["slug"], "name": cat["name"],
                "count": counts.get(cat["slug"], 0),
            } for cat in categories]
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _render_categories(rows, categories)
        return

    rows = filter_rows(
        rows,
        category=getattr(args, "category", None),
        provider=getattr(args, "provider", None),
        search=getattr(args, "search", None),
        include_unavailable=include_unavailable,
    )
    rows = sort_rows(rows, getattr(args, "sort", "calls") or "calls")
    total = len(rows)
    limit = None if getattr(args, "all", False) else getattr(
        args, "limit", DEFAULT_LIMIT
    )
    if limit is not None and limit >= 0:
        shown = rows[:limit]
    else:
        shown = rows
    if getattr(args, "json", False):
        print(json.dumps(shown, ensure_ascii=False, indent=2))
        return
    if not shown:
        print("no matching models")
        return
    _render_table(shown)
    if len(shown) < total:
        print(f"\n{len(shown)} of {total} models shown; "
              "use --all or --limit N")
