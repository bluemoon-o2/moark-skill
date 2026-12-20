"""Shared helpers for the moark model, dataset, training and workflow CLI."""
import json
import sys
import time
from datetime import datetime, timezone

from moark_api import fail
from moark_util import disp_width, fit, fmt_ms, pad

SORT_FIELDS = ("hot", "downloads", "likes", "updatedAt")
MODEL_TYPES = ("base", "lora")
PUBLIC_VISIBILITY = ("public", "private")


# ---------------------------------------------------------------- parsing ----
def parse_json_text(raw, label="JSON"):
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw
    text = str(raw).strip()
    if text == "":
        return None
    try:
        return json.loads(text)
    except ValueError:
        fail(f"invalid {label}: expected valid JSON", 1)
    return None


def read_json_file(path, label="JSON file"):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        fail(f"cannot read {label} {path}: {exc}", 1)
    return parse_json_text(text, label)


def ms_to_iso(value):
    """Normalize a millisecond timestamp (or ISO string) to ISO-8601 UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            return text
        try:
            value = float(text)
        except (TypeError, ValueError):
            return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num > 100000000000:
        num = num / 1000.0
    try:
        return datetime.fromtimestamp(num).astimezone(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (TypeError, ValueError, OSError):
        return None


def now_iso():
    return datetime.fromtimestamp(time.time()).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def visibility_int(raw, default=0):
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return 1 if raw else 0
    if isinstance(raw, (int, float)):
        return 1 if int(raw) else 0
    text = str(raw).strip().lower()
    if text in ("public", "1", "true", "yes", "open"):
        return 1
    if text in ("private", "0", "false", "no", "hidden"):
        return 0
    fail(f"invalid visibility '{raw}' (use public or private)", 1)
    return default


def visibility_text(value):
    try:
        return "public" if int(value or 0) else "private"
    except (TypeError, ValueError):
        return str(value or "-")


def visibility_name(raw, default="private"):
    if raw is None or raw == "":
        return default
    text = str(raw).strip().lower()
    if text in ("public", "1", "true", "yes", "open"):
        return "public"
    if text in ("private", "0", "false", "no", "hidden"):
        return "private"
    fail(f"invalid visibility '{raw}' (use public or private)", 1)
    return default


def split_ref(ref):
    """Split a model/dataset ref into (namespace, name)."""
    text = str(ref or "").strip().rstrip("/")
    if "/" in text:
        ns, name = text.split("/", 1)
        return ns.strip(), name.strip()
    return None, text


def parse_model_type(raw):
    if raw is None or str(raw).strip() == "":
        return None
    text = str(raw).strip().lower()
    if text == "all":
        return None
    if text not in MODEL_TYPES:
        fail(f"invalid model type '{raw}' (use base or lora)", 1)
    return text


def parse_id_or_text_tokens(raw_items):
    out = []
    for item in raw_items or []:
        text = str(item).strip()
        if not text:
            continue
        out.append(int(text) if text.isdigit() else text)
    return out


# ---------------------------------------------------------------- queries ----
def clean_query(query):
    return {
        key: value for key, value in (query or {}).items()
        if value is not None and value != ""
    }


def build_list_query(page=1, size=20, sort_field=None, extra=None):
    query = {"page": int(page or 1), "size": int(size or 20)}
    if sort_field:
        text = str(sort_field).strip()
        if text not in SORT_FIELDS:
            fail(
                f"invalid sort-field '{sort_field}' "
                f"(use {', '.join(SORT_FIELDS)})",
                1,
            )
        query["sort_field"] = text
    for key, value in (extra or {}).items():
        if value is not None and value != "":
            query[key] = value
    return query


def list_items(data, key="items"):
    """Return (items, total) from the different list envelopes."""
    if isinstance(data, dict):
        items = data.get(key) or data.get("items") or data.get("list") or []
        if not isinstance(items, list):
            items = []
        total = data.get("total")
        if total is None:
            total = len(items)
        return items, int(total)
    if isinstance(data, list):
        return data, len(data)
    return [], 0


def unwrap_result(data):
    if isinstance(data, dict):
        inner = data.get("data")
        if isinstance(inner, (dict, list)) and len(data) <= 3:
            return inner
    return data


# -------------------------------------------------------------- display ----
def render_pairs(pairs):
    pairs = [(label, value) for label, value in pairs if value not in (None, "")]
    if not pairs:
        return
    width = max(disp_width(str(label)) for label, _ in pairs)
    for label, value in pairs:
        print(f"{pad(str(label), width)}  {value}")


def render_table(rows, columns, empty="no items"):
    """Render rows through columns: (header, getter, cap, right)."""
    if not rows:
        print(empty)
        return
    cells = []
    for row in rows:
        cells.append([str(getter(row) if getter else "-") for _, getter, _, _ in columns])
    widths = []
    for index, (name, _getter, cap, _right) in enumerate(columns):
        width = disp_width(name)
        for line in cells:
            width = max(width, disp_width(line[index]))
        widths.append(min(width, cap))
    header = "  ".join(
        pad(name, widths[index])
        for index, (name, _getter, _cap, _right) in enumerate(columns)
    ).rstrip()
    print(header)
    for line in cells:
        print("  ".join(
            pad(fit(line[index], widths[index]),
                widths[index], right=columns[index][3])
            for index in range(len(columns))
        ).rstrip())


def render_records(items, columns=None, empty="no items"):
    if not items:
        print(empty)
        return
    if not isinstance(items, list):
        items = [items]
    if columns is None:
        keys = []
        for item in items:
            if isinstance(item, dict):
                for key in item.keys():
                    if key not in keys:
                        keys.append(key)
        if not keys:
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return
        columns = [
            (str(key).upper(), (lambda row, k=key: row.get(k) if isinstance(row, dict) else "-"), 32, False)
            for key in keys
        ]
    render_table(items, columns, empty=empty)


def render_footer(shown, total, page, size, label):
    if total is None:
        return
    print(f"\n{shown} of {total} {label} (page {page}, size {size})")


# ---------------------------------------------------- models/datasets ----
def model_ref_of(item):
    info = item.get("namespace_info") if isinstance(item.get("namespace_info"), dict) else {}
    ns = item.get("namespace") or info.get("path") or "-"
    return f"{ns}/{item.get('name') or '-'}"


def render_models(items, empty="no models"):
    render_table(items, [
        ("ID", lambda r: r.get("id") if r.get("id") is not None else "-", 8, True),
        ("MODEL", model_ref_of, 46, False),
        ("TYPE", lambda r: r.get("model_type") or "-", 6, False),
        ("VIS", lambda r: visibility_text(r.get("visibility")), 7, False),
        ("DOWNLOADS", lambda r: f"{int(r.get('downloads') or 0):,}", 9, True),
        ("LIKES", lambda r: f"{int(r.get('likes') or 0):,}", 6, True),
        ("UPDATED", lambda r: fmt_ms(r.get("updated_at")), 16, False),
        ("SCORE", lambda r: str(r.get("score") or 0), 7, True),
    ], empty=empty)


def dataset_ref_of(item):
    info = item.get("namespace_info") if isinstance(item.get("namespace_info"), dict) else {}
    ns = item.get("namespace") or info.get("path") or "-"
    return f"{ns}/{item.get('name') or '-'}"


def render_datasets(items, empty="no datasets"):
    render_table(items, [
        ("ID", lambda r: r.get("id") if r.get("id") is not None else "-", 8, True),
        ("DATASET", dataset_ref_of, 40, False),
        ("TITLE", lambda r: r.get("title") or "-", 30, False),
        ("VIS", lambda r: visibility_text(r.get("visibility")), 7, False),
        ("DOWNLOADS", lambda r: f"{int(r.get('downloads') or 0):,}", 9, True),
        ("LIKES", lambda r: f"{int(r.get('likes') or 0):,}", 6, True),
        ("UPDATED", lambda r: fmt_ms(r.get("updated_at")), 16, False),
    ], empty=empty)


def render_tags(tags, empty="no tags"):
    if not tags:
        print(empty)
        return
    if not isinstance(tags, list):
        print(json.dumps(tags, ensure_ascii=False, indent=2))
        return
    rows = []
    for tag in tags:
        if not isinstance(tag, dict):
            rows.append({"-": "-", "slug": "-", "name": str(tag), "category": "-"})
            continue
        cats = tag.get("categories") or []
        category = ", ".join(
            str(cat.get("name") or cat.get("slug") or "")
            for cat in cats if isinstance(cat, dict)
        ) or tag.get("category") or "-"
        rows.append({
            "id": tag.get("id") if tag.get("id") is not None else "-",
            "slug": tag.get("slug") or "-",
            "name": tag.get("name") or "-",
            "category": category,
        })
    render_table(rows, [
        ("ID", lambda r: r.get("id"), 8, True),
        ("SLUG", lambda r: r.get("slug"), 24, False),
        ("NAME", lambda r: r.get("name"), 30, False),
        ("CATEGORY", lambda r: r.get("category"), 24, False),
    ], empty=empty)


# ---------------------------------------------------------------- safety ----
def confirm_delete(lines, yes):
    if yes:
        return
    if not sys.stdin.isatty():
        fail("refusing to delete without --yes (stdin is not a TTY)", 1)
    for line in lines:
        print(line)
    if input("Type DELETE to confirm: ").strip() != "DELETE":
        fail("confirmation did not match; aborted", 1)


def generic_body(args, rest=(), label="body"):
    """Read a JSON mutation body from --body-file/--body-json or positionals."""
    body_file = getattr(args, "body_file", None)
    if body_file:
        return read_json_file(body_file, "--body-file")
    body_json = getattr(args, "body_json", None)
    if body_json is not None:
        return parse_json_text(body_json, "--body-json")
    if rest:
        joined = " ".join(str(item) for item in rest)
        try:
            return json.loads(joined)
        except ValueError:
            pass
        return parse_id_or_text_tokens(rest)
    return {}
