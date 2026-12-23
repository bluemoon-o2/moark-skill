"""GPU marketplace listing and wallet balance commands."""
import json
import os
import time
import urllib.parse

from moark_api import Client, MoarkError, build_client, fail, namespace_of
from moark_util import fmt_ms, pad

DEFAULT_PAY_BASE = os.environ.get("MOARK_PAY_BASE", "")


# ------------------------------------------------------------- products ----
def fetch_products(client, page_size=100, max_pages=20):
    """Fetch every machine product from /market/products."""
    items = []
    total = None
    for page in range(1, max_pages + 1):
        data = client.request(
            "GET", "/market/products", query={"page": page, "size": page_size}
        )
        if isinstance(data, list):
            items.extend(data)
            break
        batch = data.get("items") or []
        items.extend(batch)
        total = data.get("total")
        if not batch or total is None or len(items) >= int(total):
            break
    return items


def product_available(product, now_ms=None):
    """Mirror the dashboard's availability rule for a machine product."""
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    if (product.get("gpu_idle") or 0) <= 0:
        return False
    if (product.get("health_status") or 0) == 0:
        return False
    expired = product.get("expired_at") or 0
    try:
        if float(expired) <= now_ms:
            return False
    except (TypeError, ValueError):
        pass
    return True


def product_state(product, now_ms=None):
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    try:
        expired = float(product.get("expired_at") or 0) <= now_ms
    except (TypeError, ValueError):
        expired = False
    if expired:
        return "expired"
    if (product.get("health_status") or 0) == 0:
        return "down"
    if (product.get("gpu_idle") or 0) <= 0:
        return "full"
    return "ok"


def aggregate_models(catalog, products, now_ms=None):
    """Group machine products by GPU model, using /market/gpus for metadata."""
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    rows = {}
    for gpu in catalog or []:
        name = gpu.get("gpu_model")
        if not name:
            continue
        rows[name] = {
            "model": name,
            "vendor": gpu.get("vendor_label") or gpu.get("vendor") or "-",
            "vram": gpu.get("vram") or 0,
            "type": "cpu" if gpu.get("cpu") else (gpu.get("type") or "gpu"),
            "machines": 0,
            "idle": 0,
            "total": 0,
            "_prices": [],
            "_all_prices": [],
        }
    for product in products or []:
        name = product.get("gpu_model") or "?"
        row = rows.get(name)
        if row is None:
            row = rows[name] = {
                "model": name, "vendor": "-",
                "vram": product.get("vram") or 0,
                "type": "cpu" if product.get("cpu_product") else "gpu",
                "machines": 0, "idle": 0, "total": 0,
                "_prices": [], "_all_prices": [],
            }
        row["machines"] += 1
        row["total"] += int(product.get("gpu_num") or 0)
        price = product.get("hour_price")
        try:
            price = float(price) if price not in (None, "") else 0.0
        except (TypeError, ValueError):
            price = 0.0
        if price > 0:
            row["_all_prices"].append(price)
        if product_available(product, now_ms):
            row["idle"] += int(product.get("gpu_idle") or 0)
            if price > 0:
                row["_prices"].append(price)
    result = []
    for row in rows.values():
        prices = row.pop("_prices")
        all_prices = row.pop("_all_prices")
        pool = prices or all_prices
        row["hour_price"] = min(pool) if pool else None
        result.append(row)
    result.sort(key=lambda r: (-r["idle"], -r["total"], r["model"]))
    return result


def _money(value):
    if value is None:
        return "-"
    try:
        return f"¥{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value)


# --------------------------------------------------------------- commands ---
def cmd_gpus(args):
    client, _cfg, _source = build_client(args)
    catalog = client.request("GET", "/market/gpus") or []
    products = fetch_products(client)
    now_ms = time.time() * 1000
    if args.machines:
        rows = []
        needle = (args.model or "").lower()
        for product in products:
            model = product.get("gpu_model") or "?"
            if needle and needle not in model.lower():
                continue
            is_cpu = bool(product.get("cpu_product"))
            if args.type == "gpu" and is_cpu:
                continue
            if args.type == "cpu" and not is_cpu:
                continue
            if args.available and not product_available(product, now_ms):
                continue
            rows.append(product)
        rows.sort(key=lambda p: (
            -(int(p.get("gpu_idle") or 0)), p.get("gpu_model") or "",
            p.get("machine_ident") or "",
        ))
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return
        if not rows:
            print("no matching GPU products")
            return
        columns = [
            ("ID", 6, True), ("MODEL", 24, False), ("MACHINE", 36, False),
            ("REGION", 26, False), ("IDLE", 5, True), ("TOTAL", 6, True),
            ("¥/H", 8, True), ("STATE", 8, False),
        ]
        print("  ".join(pad(n, w, r) for n, w, r in columns).rstrip())
        for p in rows:
            price = p.get("hour_price")
            values = [
                str(p.get("product_id", "-")),
                str(p.get("gpu_model") or "-"),
                str(p.get("machine_ident") or "-")[:36],
                str(p.get("region") or "-")[:26],
                str(p.get("gpu_idle") or 0),
                str(p.get("gpu_num") or 0),
                _money(price) if price else "-",
                product_state(p, now_ms),
            ]
            print("  ".join(
                pad(v, w, r) for v, (_, w, r) in zip(values, columns)
            ).rstrip())
        return

    rows = aggregate_models(catalog, products, now_ms)
    needle = (args.model or "").lower()
    if needle:
        rows = [r for r in rows if needle in r["model"].lower()]
    if args.type != "all":
        rows = [r for r in rows if r["type"] == args.type]
    if args.available:
        rows = [r for r in rows if r["idle"] > 0]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not rows:
        print("no matching GPUs")
        return
    columns = [
        ("MODEL", 24, False), ("VENDOR", 12, False), ("VRAM", 7, True),
        ("MACHINES", 9, True), ("IDLE", 6, True), ("TOTAL", 6, True),
        ("¥/H", 9, True),
    ]
    print("  ".join(pad(n, w, r) for n, w, r in columns).rstrip())
    for row in rows:
        values = [
            row["model"], row["vendor"],
            f"{row['vram']}G" if row["vram"] else "-",
            str(row["machines"]), str(row["idle"]), str(row["total"]),
            _money(row["hour_price"]),
        ]
        print("  ".join(
            pad(v, w, r) for v, (_, w, r) in zip(values, columns)
        ).rstrip())


# ---------------------------------------------------------------- wallet ----
def pay_base_for(base):
    """Derive the /api/pay base from the dashboard /api/base URL."""
    if DEFAULT_PAY_BASE:
        return DEFAULT_PAY_BASE.rstrip("/")
    base = (base or "https://moark.com/api/base").rstrip("/")
    if base.endswith("/base"):
        return base[:-4] + "pay"
    parsed = urllib.parse.urlsplit(base)
    return f"{parsed.scheme}://{parsed.netloc}/api/pay"


def _split_list(value):
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _strip_region_label(value):
    return str(value).split("(", 1)[0].strip()


def coupon_scope(client, ns, coupon):
    """Fetch /coupon/scope for one coupon (needs its ident)."""
    ident = coupon.get("ident")
    if not ident:
        return None
    try:
        scope = client.request(
            "GET", f"/{ns}/coupon/scope", query={"ident": ident}
        )
    except MoarkError:
        return None
    return scope if isinstance(scope, dict) else None


def enrich_coupons(pay, ns, coupons):
    """Attach coupon ident/vendor/region and /coupon/scope details."""
    listing = []
    try:
        data = pay.request("GET", f"/{ns}/coupons", query={"size": 100})
        listing = data.get("items") if isinstance(data, dict) else (data or [])
    except MoarkError:
        listing = []
    by_id = {}
    for item in listing or []:
        if isinstance(item, dict) and item.get("id") is not None:
            by_id[str(item.get("id"))] = item
    enriched = []
    for row in coupons or []:
        merged = dict(by_id.get(str(row.get("id")), {}))
        merged.update({key: value for key, value in row.items() if value is not None})
        scope = coupon_scope(pay, ns, merged)
        if scope is not None:
            merged["scope"] = scope
        enriched.append(merged)
    return enriched


def coupon_matches_product(coupon, product):
    """True when the coupon's vendor/region/host scope covers the product."""
    scope = coupon.get("scope") or {}
    if scope.get("coupon_scope") is False:
        return True
    if scope:
        vendors = [item.lower() for item in _split_list(scope.get("vendor"))]
        regions = [_strip_region_label(item) for item in _split_list(scope.get("region"))]
        hosts = _split_list(scope.get("hosts"))
    else:
        vendors = []
        regions = [
            _strip_region_label(item)
            for item in _split_list(coupon.get("region"))
        ]
        hosts = []
    if vendors:
        vendor = str(product.get("vendor") or "").lower()
        if vendor not in vendors:
            return False
    if regions:
        region = str(product.get("region") or "")
        if region not in regions:
            return False
    if hosts:
        host = str(product.get("machine_ident") or product.get("ident") or "")
        if host not in hosts:
            return False
    return True


def coupon_scope_text(coupon, hosts_limit=8):
    scope = coupon.get("scope") or {}
    if scope.get("coupon_scope") is False:
        return "all vendors/regions"
    vendor = scope.get("vendor") or coupon.get("vendor") or ""
    region = scope.get("region") or coupon.get("region") or ""
    hosts = scope.get("hosts") or []
    parts = []
    if vendor:
        parts.append(f"vendor={vendor}")
    if region:
        parts.append(f"region={region}")
    if hosts:
        shown = ", ".join(str(item) for item in hosts[:hosts_limit])
        rest = len(hosts) - hosts_limit
        if rest > 0:
            shown += f", ... (+{rest} more)"
        parts.append(f"hosts={shown}")
    return "  ".join(parts) or "all vendors/regions"


def cmd_balance(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pay = Client(client.cookie, pay_base_for(client.base),
                 client.timeout, namespace=ns)
    wallet = pay.request("GET", f"/{ns}/wallet")
    try:
        assets = pay.request("GET", f"/{ns}/asset-overview")
    except MoarkError:
        assets = None
    coupons = (assets or {}).get("compute_coupons") or []
    coupon_details = enrich_coupons(pay, ns, coupons) if coupons else []
    if args.json:
        print(json.dumps(
            {
                "namespace": ns,
                "wallet": wallet,
                "asset_overview": assets,
                "coupons": coupon_details,
            },
            ensure_ascii=False, indent=2,
        ))
        return
    compute = wallet.get("coupon_compute_balance")
    if compute is None and assets:
        compute = assets.get("total_asset_balance")
    cash = wallet.get("balance", 0)
    cash_coupons = wallet.get("coupon_cash_balance", 0)
    total = None
    if assets:
        total = assets.get("total_asset_balance")
    if total is None:
        try:
            total = float(compute or 0) + float(cash or 0) + float(cash_coupons or 0)
        except (TypeError, ValueError):
            total = None
    credit = wallet.get("credit_overview") or {}
    coupons = (assets or {}).get("compute_coupons") or []
    lines = [
        ("namespace", ns),
        ("算力余额", _money(compute)),
        ("现金余额", _money(cash)),
        ("现金券", _money(cash_coupons)),
        ("资产合计", _money(total)),
    ]
    if credit.get("opened") or credit.get("available_amount"):
        lines.append(("信用额度", _money(credit.get("available_amount"))))
    # pad() accounts for CJK width, so a fixed 12-column label box works.
    for label, value in lines:
        print(f"{pad(label, 12)}{value}")
    if not args.no_coupons and coupons:
        print()
        cols = [("COUPON", 10, False), ("BALANCE", 10, True),
                ("EXPIRES", 20, False)]
        print("  ".join(pad(n, w, r) for n, w, r in cols).rstrip())
        for coupon in coupon_details:
            vals = [
                f"#{coupon.get('id', '-')}",
                _money(coupon.get("balance")),
                fmt_ms(coupon.get("expired_at")),
            ]
            print("  ".join(
                pad(v, w, r) for v, (_, w, r) in zip(vals, cols)
            ).rstrip())
            print("  " + coupon_scope_text(coupon))
