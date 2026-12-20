"""Order history for the moark billing dashboard."""
import json

from moark_api import Client, build_client, fail, namespace_of
from moark_market import pay_base_for
from moark_util import disp_width, fit, fmt_cost, fmt_ms, pad

STATUS_LABELS = {
    "pending": "待支付",
    "paid": "已支付",
    "receipt": "待审核",
    "cancel": "已取消",
    "refunded": "已退款",
    "settle": "已结算",
    "audit_rejected": "订单关闭",
}


def _generic(value):
    return "" if value is None else str(value)


def status_text(status):
    status = _generic(status) or "-"
    label = STATUS_LABELS.get(status)
    return f"{status} {label}" if label else status


def pay_client(client, ns):
    return Client(client.cookie, pay_base_for(client.base),
                  client.timeout, namespace=ns)


def build_query(args):
    query = {
        "page": int(getattr(args, "page", 1) or 1),
        "size": int(getattr(args, "size", 20) or 20),
    }
    if query["page"] < 1:
        fail("--page must be >= 1", 1)
    if query["size"] < 1:
        fail("--size must be >= 1", 1)
    status = getattr(args, "status", None)
    if status and status != "all":
        query["status"] = status
    service_type = getattr(args, "service_type", None)
    if service_type and service_type != "all":
        query["service_types"] = [service_type]
    name = getattr(args, "name", None)
    if name:
        query["name"] = name
    resource = getattr(args, "resource", None)
    if resource not in (None, ""):
        text = str(resource).strip()
        if not text.isdigit():
            fail("--resource must be an integer service object id", 1)
        query["resource"] = int(text)
    creator = getattr(args, "creator", None)
    if creator not in (None, ""):
        text = str(creator).strip()
        if not text.isdigit():
            fail("--creator must be an integer user id", 1)
        query["creator"] = int(text)
    return query


def fetch_orders(pay, ns, query):
    data = pay.request("GET", f"/{ns}/orders", query=query)
    if isinstance(data, dict):
        return data
    items = data or []
    return {"total": len(items), "items": items}


def get_order(pay, ns, ident):
    return pay.request("GET", f"/{ns}/order", query={"ident": ident})


def order_resource(order):
    value = order.get("resource")
    if value not in (None, "", 0):
        return value
    return order.get("service_obj_id") or "-"


def order_name(order):
    props = order.get("props") or {}
    name = props.get("name") or props.get("title") or ""
    service_type = order.get("service_type") or "-"
    return f"{service_type}: {name}" if name else service_type


def render_orders(items, total, page, size):
    columns = [
        ("IDENT", 22, False), ("MODEL", 30, False), ("STATUS", 14, False),
        ("AMOUNT/PRICE", 19, False), ("PAYMENT", 8, False),
        ("CREATED", 16, False), ("RESOURCE", 10, True),
    ]
    print("  ".join(pad(n, w, r) for n, w, r in columns).rstrip())
    for order in items:
        amount = order.get("amount")
        price = order.get("price")
        values = [
            fit(_generic(order.get("ident") or "-"), 22),
            fit(order_name(order), 30),
            fit(status_text(order.get("status")), 14),
            f"{fmt_cost(amount)} / {fmt_cost(price)}",
            fit(_generic(order.get("payment") or "-"), 8),
            fmt_ms(order.get("created_at")),
            _generic(order_resource(order)),
        ]
        print("  ".join(
            pad(value, width, right)
            for value, (_, width, right) in zip(values, columns)
        ).rstrip())
    start = (page - 1) * size + 1 if items else 0
    end = start + len(items) - 1 if items else 0
    pages = max(1, (int(total or 0) + size - 1) // size)
    print(f"total {total}  showing {start}-{end}  page {page}/{pages}")


def _render_pairs(pairs):
    pairs = [(label, value) for label, value in pairs
             if value not in (None, "")]
    if not pairs:
        return
    width = max(disp_width(label) for label, _ in pairs)
    for label, value in pairs:
        print(f"{pad(label, width)}  {value}")


def render_order(order):
    print(f"Order {order.get('ident')}  [{status_text(order.get('status'))}]")
    _render_pairs([
        ("id", order.get("id")),
        ("ident", order.get("ident")),
        ("type", order.get("type")),
        ("status", order.get("status")),
        ("service_type", order.get("service_type")),
        ("service", order.get("service")),
        ("service_obj_id", order.get("service_obj_id")),
        ("resource", order.get("resource")),
        ("quantity", order.get("quantity")),
        ("amount", fmt_cost(order.get("amount"))),
        ("price", fmt_cost(order.get("price"))),
        ("balance", fmt_cost(order.get("balance"))),
        ("payment", order.get("payment") or "-"),
        ("payment_scene", order.get("payment_scene")),
        ("vendor", order.get("vendor")),
        ("invoice", order.get("invoice")),
        ("creator", order.get("creator")),
        ("created_at", fmt_ms(order.get("created_at"))),
        ("paid_at", fmt_ms(order.get("paid_at"))),
        ("updated_at", fmt_ms(order.get("updated_at"))),
        ("expired_at", fmt_ms(order.get("expired_at"))),
    ])
    detail = order.get("price_detail") or {}
    if detail:
        print("\nPrice breakdown")
        _render_pairs([
            ("origin_amount", fmt_cost(detail.get("origin_amount"))),
            ("amount", fmt_cost(detail.get("amount"))),
            ("price", fmt_cost(detail.get("price"))),
            ("balance", fmt_cost(detail.get("balance"))),
            ("available_balance", fmt_cost(detail.get("available_balance"))),
            ("coupon_amount", fmt_cost(detail.get("coupon_amount"))),
            ("cash_coupon_amount", fmt_cost(detail.get("cash_coupon_amount"))),
            ("compute_coupon_amount", fmt_cost(detail.get("compute_coupon_amount"))),
            ("discount_coupon_amount", fmt_cost(detail.get("discount_coupon_amount"))),
            ("discount_rate", detail.get("discount_rate")),
            ("coupons", len(detail.get("coupons") or [])),
        ])
    props = order.get("props") or {}
    if props:
        print("\nProps")
        machine = props.get("machine_info") or {}
        image = props.get("image_info") or {}
        _render_pairs([
            ("name", props.get("name") or props.get("title")),
            ("region", props.get("region")),
            ("vendor", props.get("vendor")),
            ("sale_mode", props.get("sale_mode")),
            ("billing_type", props.get("billing_type")),
            ("product_id", props.get("product_id")),
            ("unit_price", fmt_cost(props.get("unit_price"))),
            ("gpu_num", props.get("gpu_num")),
            ("purchase_quantity", props.get("purchase_quantity")),
            ("image_id", props.get("image_id")),
            ("instance_ident", props.get("instance_ident")),
            ("machine_ident", machine.get("ident")),
            ("machine_gpu", machine.get("gpu_model")),
            ("image", image.get("ident")),
            ("framework", image.get("framework")),
            ("language", image.get("language")),
        ])


def cmd_orders(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pay = pay_client(client, ns)
    action = (getattr(args, "orders_cmd", None) or "list").lower()
    if action in ("ls", "list"):
        query = build_query(args)
        data = fetch_orders(pay, ns, query)
        if getattr(args, "json", False):
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        items = data.get("items") or []
        total = data.get("total")
        if total is None:
            total = len(items)
        if not items:
            print("no matching orders")
            return
        render_orders(items, total, query["page"], query["size"])
        return
    if action in ("show", "get", "detail"):
        ident = getattr(args, "ident", None)
        if not ident:
            fail("usage: moark orders show <ident>", 1)
        order = get_order(pay, ns, str(ident).strip())
        if getattr(args, "json", False):
            print(json.dumps(order, ensure_ascii=False, indent=2))
            return
        if not order:
            fail(f"order not found: {ident}", 1)
        render_order(order)
        return
    fail(f"unknown orders action: {action} (use list/show)", 1)
