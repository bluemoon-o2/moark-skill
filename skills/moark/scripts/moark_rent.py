"""Compute-market rental orders (下单租卡)."""
import json
import sys
import time

from moark_api import Client, MoarkError, build_client, fail, list_instances, namespace_of
from moark_market import (
    coupon_matches_product,
    coupon_scope_text,
    enrich_coupons,
    fetch_products,
    pay_base_for,
    product_state,
)
from moark_orders import status_text
from moark_util import fit, fmt_cost, fmt_ms, pad

BILLING_LABELS = {
    "pay_as_you_go": "按量收费",
    "daily": "包日",
    "weekly": "包周",
    "monthly": "包月",
}
BILLING_ALIASES = {
    "pay_as_you_go": "pay_as_you_go",
    "payg": "pay_as_you_go",
    "hourly": "pay_as_you_go",
    "day": "daily",
    "daily": "daily",
    "week": "weekly",
    "weekly": "weekly",
    "month": "monthly",
    "monthly": "monthly",
}
IMAGE_ACTIONS = ("images", "image", "img")
QUOTE_ACTIONS = ("quote", "price", "preview")
CREATE_ACTIONS = ("create", "new", "order")


def normalize_billing_type(raw):
    text = (raw or "pay_as_you_go").strip().lower().replace("-", "_")
    chosen = BILLING_ALIASES.get(text)
    if not chosen:
        fail(
            f"invalid --billing '{raw}' "
            "(use pay_as_you_go|daily|weekly|monthly)",
            1,
        )
    return chosen


def billing_label(billing):
    label = BILLING_LABELS.get(billing)
    return f"{billing} ({label})" if label else billing


def _site_base(base):
    base = (base or "https://moark.com/api/base").rstrip("/")
    if base.endswith("/api/base"):
        return base[:-len("/api/base")]
    return base


def pay_url_for(base, ns, ident):
    return f"{_site_base(base)}/{ns}/dashboard/billing/orders/{ident}/pay"


def pay_client_for(client, ns):
    return Client(
        client.cookie,
        pay_base_for(client.base),
        client.timeout,
        namespace=ns,
    )


def active_compute_coupons(pay, ns):
    """Return the active compute coupons enriched with vendor/region scope."""
    try:
        assets = pay.request("GET", f"/{ns}/asset-overview")
    except MoarkError:
        return None
    coupons = (assets or {}).get("compute_coupons") or []
    return enrich_coupons(pay, ns, coupons)


def matching_coupons(coupons, product):
    return [
        coupon for coupon in (coupons or [])
        if coupon_matches_product(coupon, product)
    ]


def fetch_wallet(pay, ns):
    try:
        wallet = pay.request("GET", f"/{ns}/wallet")
    except MoarkError:
        return None
    return wallet if isinstance(wallet, dict) else None


def _float(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def payg_funding_error(product, wallet, matched_coupons):
    """Explain an impossible pay-as-you-go order before the server rejects it."""
    if wallet is None or matched_coupons is None or matched_coupons:
        return None
    cash = _float(wallet.get("balance"))
    credit = _float((wallet.get("credit_overview") or {}).get("available_amount"))
    if cash > 0 or credit > 0:
        return None
    return (
        f"no active compute coupon covers product {product.get('product_id')} "
        f"(vendor={product.get('vendor')}, region={product.get('region')}, "
        f"host={product.get('machine_ident')}); cash balance is ¥0. "
        "Run `moark balance` to see coupon vendor/region/host scopes and pick a "
        "covered product."
    )


def render_coupon_lines(matched_coupons):
    if matched_coupons is None:
        return
    if not matched_coupons:
        print("Coupon    none matches this product")
        return
    for coupon in matched_coupons:
        print(
            f"Coupon    #{coupon.get('id', '-')} "
            f"{fmt_cost(coupon.get('balance'))} "
            f"expires {fmt_ms(coupon.get('expired_at'))}  "
            f"{coupon_scope_text(coupon)}"
        )


def flatten_images(tree):
    """Flatten the /market/images label tree into image records."""
    if isinstance(tree, dict):
        tree = tree.get("items") or tree.get("images") or []
    out = []

    def walk(nodes):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            image = node.get("image")
            if isinstance(image, dict) and image.get("id") is not None:
                out.append(image)
            elif "id" in node and node.get("ident"):
                # Already a flat image record.
                out.append(node)
            if node.get("children"):
                walk(node.get("children"))

    walk(tree)
    return out


def image_label(image):
    parts = []
    for first, second in (
        ("framework", "framework_version"),
        ("language", "language_version"),
        ("driver", "driver_version"),
    ):
        value = " ".join(
            str(piece) for piece in (image.get(first), image.get(second))
            if piece not in (None, "")
        )
        if value:
            parts.append(value)
    return " / ".join(parts) or str(image.get("ident") or "-")


def resolve_image(images, spec=None):
    """Resolve --image by id or by keyword; default to the first image."""
    if not images:
        fail("this product has no available images", 1)
    if spec in (None, ""):
        return images[0]
    text = str(spec).strip()
    lower = text.lower()
    for image in images:
        if str(image.get("id")) == text:
            return image
    for image in images:
        if str(image.get("ident") or "").lower() == lower:
            return image
    matches = []
    for image in images:
        haystack = " ".join(
            str(image.get(key) or "")
            for key in (
                "ident", "framework", "framework_version", "language",
                "language_version", "driver", "driver_version", "vendor",
                "region",
            )
        ).lower()
        if lower in haystack:
            matches.append(image)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        choices = ", ".join(
            f"{item.get('id')} ({image_label(item)})" for item in matches[:10]
        )
        fail(
            f"ambiguous --image '{spec}': matches {choices}; pass an image id",
            1,
        )
    fail(
        f"image not found: {spec} (use `moark rent images <product>` to list ids)",
        1,
    )


def resolve_product(products, ref):
    """Resolve a product by product_id, machine_ident, or unique GPU model."""
    text = str(ref or "").strip()
    if not text:
        fail("product selector required", 1)
    if text.isdigit():
        wanted = int(text)
        for product in products:
            if int(product.get("product_id") or 0) == wanted:
                return product
        fail(
            f"product not found: {ref} "
            "(use `moark gpus --machines --available` to list product ids)",
            1,
        )
    lower = text.lower()
    for product in products:
        ident = str(product.get("machine_ident") or "").lower()
        if ident and lower in (ident, str(product.get("ident") or "").lower()):
            return product
    machine_matches = [
        product for product in products
        if lower in str(product.get("machine_ident") or "").lower()
    ]
    if len(machine_matches) == 1:
        return machine_matches[0]
    if len(machine_matches) > 1:
        _fail_ambiguous_product(ref, machine_matches)
    model_matches = [
        product for product in products
        if lower == str(product.get("gpu_model") or "").lower()
    ]
    if len(model_matches) == 1:
        return model_matches[0]
    if len(model_matches) > 1:
        _fail_ambiguous_product(ref, model_matches)
    fail(
        f"product not found: {ref} "
        "(use `moark gpus --machines --available` to list product ids)",
        1,
    )


def _fail_ambiguous_product(ref, matches):
    choices = ", ".join(
        f"{item.get('product_id')} ({item.get('gpu_model')} / "
        f"{item.get('machine_ident')})"
        for item in matches[:10]
    )
    fail(
        f"ambiguous product '{ref}': matches {choices}; pass a product_id",
        1,
    )


def validate_product(product, gpu_num=1, now_ms=None):
    state = product_state(product, now_ms)
    if state != "ok":
        fail(
            f"product {product.get('product_id')} is not available ({state})",
            1,
        )
    try:
        count = int(gpu_num)
    except (TypeError, ValueError):
        fail("--gpu-num must be a positive integer", 1)
    if count < 1:
        fail("--gpu-num must be a positive integer", 1)
    if product.get("product_type") == "virtual_gpu" and count != 1:
        fail("virtual_gpu products support --gpu-num 1 only", 1)
    idle = int(product.get("gpu_idle") or 0)
    if count > idle:
        fail(
            f"--gpu-num {count} exceeds idle GPUs on product "
            f"{product.get('product_id')} ({idle} idle)",
            1,
        )
    return count


def build_rent_payload(product, image, gpu_num=1, billing="pay_as_you_go",
                       quantity=1):
    billing = normalize_billing_type(billing)
    try:
        count = int(gpu_num)
        units = int(quantity)
    except (TypeError, ValueError):
        fail("--gpu-num and --quantity must be positive integers", 1)
    if units < 1:
        fail("--quantity must be a positive integer", 1)
    if billing == "pay_as_you_go":
        units = 1  # the dashboard fixes this to 1 for hourly billing
    return {
        "product_id": product.get("product_id"),
        "image_id": image.get("id") if isinstance(image, dict) else image,
        "gpu_num": count,
        "billing_type": billing,
        "purchase_quantity": units,
        "service_type": "market",
    }


def render_images(images):
    if not images:
        print("no images available for this product")
        return
    columns = [
        ("ID", 5, True), ("FRAMEWORK", 14, False), ("VERSION", 10, False),
        ("LANGUAGE", 14, False), ("DRIVER", 16, False), ("IDENT", 56, False),
    ]
    print("  ".join(pad(name, width, right) for name, width, right in columns).rstrip())
    for image in images:
        language = " ".join(
            str(part) for part in (
                image.get("language"), image.get("language_version")
            ) if part not in (None, "")
        )
        driver = " ".join(
            str(part) for part in (
                image.get("driver"), image.get("driver_version")
            ) if part not in (None, "")
        )
        values = [
            str(image.get("id", "-")),
            fit(image.get("framework") or "-", 14),
            fit(image.get("framework_version") or "-", 10),
            fit(language or "-", 14),
            fit(driver or "-", 16),
            fit(image.get("ident") or "-", 56),
        ]
        print("  ".join(
            pad(value, width, right)
            for value, (_, width, right) in zip(values, columns)
        ).rstrip())


def render_rent_summary(ns, product, image, payload, price, matched_coupons=None):
    print(
        f"Product   {product.get('product_id')}  {product.get('gpu_model')}  "
        f"{product.get('vram')}GB  {product.get('machine_ident')}  "
        f"({product.get('region')})"
    )
    print(
        f"Capacity  {product.get('gpu_idle')}/{product.get('gpu_num')} idle  "
        f"list {fmt_cost(product.get('hour_price'))}/h"
    )
    print(f"Image     {image.get('id')}  {image_label(image)}")
    print(
        f"Order     GPU x{payload['gpu_num']}  "
        f"billing {billing_label(payload['billing_type'])}  "
        f"quantity {payload['purchase_quantity']}  owner {ns}"
    )
    price = price or {}
    print(
        f"Price     {fmt_cost(price.get('price'))} payable  "
        f"amount {fmt_cost(price.get('amount'))}  "
        f"origin {fmt_cost(price.get('origin_amount'))}  "
        f"coupons {fmt_cost(price.get('coupon_amount'))}  "
        f"balance {fmt_cost(price.get('available_balance'))}"
    )
    render_coupon_lines(matched_coupons)
    if payload["billing_type"] == "pay_as_you_go":
        print("Note      pay_as_you_go bills hourly from compute balance; upfront price is ¥0")


def extract_order_fields(response):
    if not isinstance(response, dict):
        return "", ""
    data = response
    if "ident" not in data:
        for key in ("order", "data"):
            sub = data.get(key)
            if isinstance(sub, dict) and sub.get("ident"):
                data = sub
                break
    return str(data.get("ident") or ""), str(data.get("status") or "")


def wait_for_instance(client, ns, order, timeout=180, interval=3.0):
    """Poll the instance list until the ordered instance appears or times out."""
    props = order.get("props") if isinstance(order, dict) else {}
    target_ident = (props or {}).get("instance_ident")
    resource = None
    if isinstance(order, dict):
        resource = order.get("resource") or order.get("service_obj_id")
    try:
        deadline = time.time() + max(0.0, float(timeout or 0))
    except (TypeError, ValueError):
        deadline = time.time() + 180
    while True:
        try:
            items = list_instances(client, ns)
        except MoarkError:
            items = []
        for inst in items or []:
            if target_ident and inst.get("ident") == target_ident:
                return inst
            if resource not in (None, "", 0) and str(inst.get("id")) == str(resource):
                return inst
        remaining = deadline - time.time()
        if remaining <= 0:
            return None
        time.sleep(min(float(interval or 0), remaining))


def _fetch_order_detail(pay, ns, ident):
    if not ident:
        return {}
    try:
        detail = pay.request("GET", f"/{ns}/order", query={"ident": ident})
        return detail if isinstance(detail, dict) else {}
    except MoarkError:
        return {}


def _print_created_order(order, ident, status, pay_url, instance,
                         waited, wait_timed_out):
    print(f"\nOrder {ident or '-'}  [{status_text(status)}]")
    if pay_url and status != "paid":
        print(f"Payment is pending; finish paying at:\n  {pay_url}")
    elif pay_url:
        print(f"Order page:\n  {pay_url}")
    props = (order or {}).get("props") or {}
    instance_ident = props.get("instance_ident")
    if instance_ident:
        print(f"Instance  {instance_ident}")
    if instance:
        print(
            f"Instance  {instance.get('ident')}  [{instance.get('status')}]  "
            f"{instance.get('gpu_model')} x{instance.get('gpu_num')}"
        )
        print(f"Next      moark show {instance.get('ident')}")
        print(f"          moark ssh {instance.get('ident')}")
    elif waited and wait_timed_out:
        print(
            "Instance is not visible yet; check `moark instances` shortly "
            "(the order is already placed)."
        )


def cmd_rent(args):
    raw = [str(item) for item in (getattr(args, "rent_args", None) or [])]
    action = "create"
    ref = None
    if raw:
        head = raw[0].lower()
        if head in IMAGE_ACTIONS:
            action = "images"
            if len(raw) != 2:
                fail("usage: moark rent images <product>", 1)
            ref = raw[1]
        elif head in QUOTE_ACTIONS:
            action = "quote"
            if len(raw) != 2:
                fail("usage: moark rent quote <product> [options]", 1)
            ref = raw[1]
        elif head in CREATE_ACTIONS:
            action = "create"
            if len(raw) != 2:
                fail("usage: moark rent create <product> [options]", 1)
            ref = raw[1]
        elif len(raw) == 1:
            ref = raw[0]
        else:
            fail(
                "usage: moark rent <product> [options] | "
                "moark rent images <product> | moark rent quote <product>",
                1,
            )
    if not ref:
        fail(
            "usage: moark rent <product> [options] | "
            "moark rent images <product> | moark rent quote <product>",
            1,
        )
    if getattr(args, "quote", False) and action == "create":
        action = "quote"

    client, cfg, _source = build_client(args)
    products = fetch_products(client)
    product = resolve_product(products, ref)

    images = flatten_images(
        client.request(
            "GET",
            "/market/images",
            query={
                "vendor": product.get("vendor") or "",
                "region": product.get("region") or "",
            },
        )
    )
    if action == "images":
        if getattr(args, "json", False):
            print(json.dumps(images, ensure_ascii=False, indent=2))
        else:
            print(
                f"Product {product.get('product_id')}  "
                f"{product.get('gpu_model')}  {product.get('machine_ident')}"
            )
            render_images(images)
        return

    ns = namespace_of(args, cfg, client)
    gpu_num = validate_product(product, getattr(args, "gpu_num", 1))
    billing = normalize_billing_type(getattr(args, "billing", "pay_as_you_go"))
    quantity = getattr(args, "quantity", 1)
    image = resolve_image(images, getattr(args, "image", None))
    payload = build_rent_payload(
        product, image, gpu_num=gpu_num, billing=billing, quantity=quantity
    )
    pay = pay_client_for(client, ns)
    price = pay.request("POST", f"/{ns}/order/price", body=payload)
    coupons = active_compute_coupons(pay, ns)
    matched = matching_coupons(coupons, product) if coupons is not None else None
    wallet = fetch_wallet(pay, ns) if billing == "pay_as_you_go" else None

    if action == "quote":
        if getattr(args, "json", False):
            print(json.dumps(
                {
                    "action": "quote",
                    "namespace": ns,
                    "request": payload,
                    "product": product,
                    "image": image,
                    "price": price,
                    "coupons": matched,
                },
                ensure_ascii=False, indent=2,
            ))
        else:
            render_rent_summary(ns, product, image, payload, price, matched)
        return

    if not getattr(args, "json", False):
        render_rent_summary(ns, product, image, payload, price, matched)
    if billing == "pay_as_you_go":
        error = payg_funding_error(product, wallet, matched)
        if error:
            fail(error, 1)
    if not getattr(args, "yes", False):
        if not sys.stdin.isatty():
            fail(
                "refusing to place an order without --yes (stdin is not a TTY); "
                "use `moark rent quote <product>` or --quote for a price preview",
                1,
            )
        answer = input("Type yes to place this order: ").strip().lower()
        if answer != "yes":
            fail("confirmation did not match; aborted", 1)

    response = pay.request("POST", f"/{ns}/orders", body=payload)
    ident, status = extract_order_fields(response)
    detail = _fetch_order_detail(pay, ns, ident)
    order = detail or (response if isinstance(response, dict) else {})
    status = str(order.get("status") or status or "")
    pay_url = pay_url_for(client.base, ns, ident) if ident else ""

    instance = None
    waited = False
    wait_timed_out = False
    if getattr(args, "wait", False) and status == "paid":
        waited = True
        instance = wait_for_instance(
            client, ns, order, getattr(args, "wait_timeout", 180)
        )
        wait_timed_out = instance is None

    if getattr(args, "json", False):
        print(json.dumps(
            {
                "action": "create",
                "namespace": ns,
                "request": payload,
                "product": product,
                "image": image,
                "price": price,
                "coupons": matched,
                "order": order,
                "order_ident": ident,
                "status": status,
                "pay_url": pay_url or None,
                "instance": instance,
                "waited": waited,
                "wait_timed_out": wait_timed_out,
            },
            ensure_ascii=False, indent=2,
        ))
    else:
        _print_created_order(
            order, ident, status, pay_url, instance, waited, wait_timed_out
        )
