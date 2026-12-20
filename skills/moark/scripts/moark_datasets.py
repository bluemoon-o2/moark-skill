"""Dataset hub commands: marketplace, account datasets, CRUD and relations."""
import json

import moark_hub as hub
from moark_api import MoarkError, build_client, fail, namespace_of
from moark_util import fmt_ms

DATASET_PATCH_FIELDS = (
    "id", "user_id", "namespace_id", "name", "title", "visibility",
    "downloads", "likes", "view_type", "organization_id", "parent_id",
    "level", "score", "created_at", "updated_at", "readme_updated_at",
)


# --------------------------------------------------------------- fetching ---
def fetch_market_datasets(client, query):
    data = client.request("GET", "/datasets", query=query)
    return hub.list_items(data, "datasets")


def fetch_account_datasets(client, ns, query):
    data = client.request("GET", f"/{ns}/datasets", query=query)
    return hub.list_items(data, "items")


def fetch_dataset_detail(client, ns, name):
    return client.request("GET", f"/{ns}/dataset/{name}")


def fetch_account_pool(client, ns):
    items, _total = fetch_account_datasets(client, ns, {"page": 1, "size": 100})
    return items


def fetch_userinfo(client):
    try:
        data = client.request("GET", "/userinfo")
    except MoarkError:
        data = {}
    return data if isinstance(data, dict) else {}


def resolve_dataset_ref(client, ns, ref, account_items=None):
    ns_part, name = hub.split_ref(ref)
    if ns_part:
        return ns_part, name
    pool = account_items if account_items is not None else fetch_account_pool(client, ns)
    for item in pool:
        if str(item.get("id")) == str(name) or item.get("name") == name:
            return item.get("namespace") or ns, item.get("name") or name
    data = client.request(
        "GET", "/datasets",
        query={"page": 1, "size": 20, "keywords": name},
    )
    found, _total = hub.list_items(data, "datasets")
    exact = [
        item for item in found
        if str(item.get("id")) == str(name) or item.get("name") == name
    ]
    if len(exact) == 1:
        return exact[0].get("namespace"), exact[0].get("name")
    lower = name.lower()
    ci = [
        item for item in found
        if str(item.get("id")) == str(name)
        or str(item.get("name") or "").lower() == lower
    ]
    uniq = {}
    for item in ci:
        uniq[(item.get("namespace"), item.get("name"))] = item
    ci = list(uniq.values())
    if len(ci) == 1:
        return ci[0].get("namespace"), ci[0].get("name")
    if ci:
        labels = ", ".join(hub.dataset_ref_of(i) for i in ci[:10])
        fail(f"ambiguous dataset '{ref}': {labels}", 1)
    fail(
        f"dataset not found: {ref} "
        "(use namespace/name, or `moark datasets market <keywords>`)",
        1,
    )
    return None, None


def resolve_account_dataset(client, ns, ref, account_items=None):
    text = str(ref).strip()
    _ns_part, name = hub.split_ref(text)
    pool = account_items if account_items is not None else fetch_account_pool(client, ns)
    for item in pool:
        if str(item.get("id")) == str(name) or str(item.get("id")) == text:
            return item
    for item in pool:
        if item.get("name") == name:
            return item
    matches = [
        item for item in pool
        if str(item.get("name") or "").lower() == name.lower()
    ]
    if len(matches) == 1:
        return matches[0]
    if matches:
        labels = ", ".join(f"#{i.get('id')}:{i.get('name')}" for i in matches)
        fail(f"ambiguous dataset '{ref}': {labels}", 1)
    fail(f"dataset not found in namespace {ns}: {ref}", 1)
    return None


# ---------------------------------------------------------------- payloads ---
def build_dataset_create_record(name, user_id, namespace_id, title=None,
                                visibility=None):
    if not name:
        fail(
            "usage: moark datasets create <name> [--title ...] "
            "[--visible public|private]",
            1,
        )
    now = hub.now_iso()
    record = {
        "id": 0,
        "user_id": int(user_id),
        "namespace_id": int(namespace_id),
        "name": str(name),
        "visibility": hub.visibility_int(visibility),
        "downloads": 0,
        "likes": 0,
        "view_type": 0,
        "organization_id": 0,
        "parent_id": 0,
        "level": "normal",
        "score": 0.0,
        "created_at": now,
        "updated_at": now,
        "readme_updated_at": now,
    }
    if title is not None:
        record["title"] = str(title)
    return record


def build_dataset_patch(record, changes=None):
    record = record if isinstance(record, dict) else {}
    if record.get("id") is None:
        fail("cannot update a dataset without an id", 1)
    now = hub.now_iso()
    base = {
        "id": int(record.get("id")),
        "user_id": int(record.get("user_id") or 0),
        "namespace_id": int(record.get("namespace_id") or 0),
        "name": str(record.get("name") or ""),
        "visibility": hub.visibility_int(record.get("visibility")),
        "downloads": int(record.get("downloads") or 0),
        "likes": int(record.get("likes") or 0),
        "view_type": int(record.get("view_type") or 0),
        "organization_id": int(record.get("organization_id") or 0),
        "parent_id": int(record.get("parent_id") or 0),
        "level": str(record.get("level") or "normal"),
        "score": float(record.get("score") or 0.0),
        "created_at": hub.ms_to_iso(record.get("created_at")) or now,
        "updated_at": hub.ms_to_iso(record.get("updated_at")) or now,
        "readme_updated_at": (
            hub.ms_to_iso(record.get("readme_updated_at")) or now
        ),
    }
    if record.get("title") is not None:
        base["title"] = str(record.get("title"))
    for key, value in (changes or {}).items():
        if value is None:
            continue
        if key in ("visibility", "visible"):
            base["visibility"] = hub.visibility_int(value, base["visibility"])
        else:
            base[key] = value
    return base


# ---------------------------------------------------------------- display ---
def render_dataset_detail(dataset):
    info = (
        dataset.get("namespace_info")
        if isinstance(dataset.get("namespace_info"), dict) else {}
    )
    ns = dataset.get("namespace") or info.get("path") or "-"
    ref = f"{ns}/{dataset.get('name') or '-'}"
    pairs = [
        ("id", dataset.get("id")),
        ("ref", ref),
        ("name", dataset.get("name")),
        ("title", dataset.get("title")),
        ("visibility", hub.visibility_text(dataset.get("visibility"))),
        ("downloads", dataset.get("downloads")),
        ("likes", dataset.get("likes")),
        ("views", dataset.get("view_type")),
        ("score", dataset.get("score")),
        ("namespace", info.get("name") and f"{info.get('name')} ({info.get('path')})"),
        ("mirror_url", dataset.get("mirror_url")),
        ("href", dataset.get("href")),
        ("created_at", fmt_ms(dataset.get("created_at"))),
        ("updated_at", fmt_ms(dataset.get("updated_at"))),
    ]
    hub.render_pairs(pairs)
    tags = dataset.get("tags")
    if isinstance(tags, list):
        print("\ntags:")
        hub.render_tags(tags)


# --------------------------------------------------------------- commands ---
def cmd_datasets(args):
    action = (getattr(args, "datasets_cmd", None) or "list").lower()
    if action in ("market", "pub", "public", "square"):
        return cmd_market(args)
    if action in ("list", "ls"):
        return cmd_list(args)
    if action in ("show", "info"):
        return cmd_show(args)
    if action in ("create", "new"):
        return cmd_create(args)
    if action in ("update", "edit"):
        return cmd_update(args)
    if action in ("delete", "rm"):
        return cmd_delete(args)
    if action == "tags":
        return cmd_tags(args)
    if action == "models":
        return cmd_models_rel(args)
    if action == "apps":
        return cmd_apps(args)
    if action in ("eval", "evaluation"):
        return cmd_eval(args)
    fail(
        f"unknown datasets action: {action} "
        "(use market/list/show/create/update/delete/tags/models/apps/eval)",
        1,
    )


def cmd_market(args):
    client, _cfg, _source = build_client(args)
    pos = getattr(args, "datasets_ref", None) or []
    keywords = getattr(args, "keywords", None) or getattr(args, "search", None)
    if pos and not keywords:
        keywords = " ".join(str(item) for item in pos)
    extra = {
        "keywords": keywords,
        "license": getattr(args, "license", None),
        "language": getattr(args, "language", None),
        "tag_slug": getattr(args, "tag_slug", None),
    }
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    query = hub.build_list_query(
        page, size, getattr(args, "sort_field", None), extra
    )
    items, total = fetch_market_datasets(client, query)
    if getattr(args, "json", False):
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    hub.render_datasets(items, empty="no matching datasets")
    hub.render_footer(len(items), total, page, size, "datasets")


def cmd_list(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    query = hub.build_list_query(page, size, getattr(args, "sort_field", None))
    items, total = fetch_account_datasets(client, ns, query)
    if getattr(args, "json", False):
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    hub.render_datasets(items, empty=f"no datasets in {ns}")
    hub.render_footer(len(items), total, page, size, "datasets")


def cmd_show(args):
    pos = getattr(args, "datasets_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark datasets show <namespace/name|name|id>", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = hub.split_ref(pos[0])
    if not ns_part:
        ns_part, name = resolve_dataset_ref(client, ns, pos[0])
    try:
        detail = fetch_dataset_detail(client, ns_part, name)
    except MoarkError as exc:
        fail(f"cannot read dataset {ns_part}/{name}: {exc}", exc.code)
    if not isinstance(detail, dict) or not detail:
        fail(f"dataset not found: {pos[0]}", 1)
    if getattr(args, "json", False):
        print(json.dumps(detail, ensure_ascii=False, indent=2))
        return
    dataset = dict(detail)
    if not dataset.get("namespace"):
        dataset["namespace"] = ns_part
    render_dataset_detail(dataset)


def cmd_create(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pos = getattr(args, "datasets_ref", None) or []
    name = getattr(args, "project", None) or (pos[0] if pos else None)
    title = getattr(args, "title", None) or (pos[1] if len(pos) > 1 else None)
    info = fetch_userinfo(client)
    user_id = info.get("id")
    namespace_id = info.get("namespace_id")
    if user_id is None or namespace_id is None:
        fail("cannot determine user_id/namespace_id from /userinfo", 2)
    body = build_dataset_create_record(
        name, user_id, namespace_id, title=title,
        visibility=getattr(args, "visible", None),
    )
    data = client.request("POST", f"/{ns}/datasets", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    res = hub.unwrap_result(data)
    if isinstance(res, dict) and res.get("id") is not None:
        print(f"created dataset {ns}/{res.get('name') or name}")
    else:
        print(
            f"dataset create request accepted for {ns}/{name} "
            "(the server returned no record; check `moark datasets list`)"
        )


def cmd_update(args):
    pos = getattr(args, "datasets_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark datasets update <id|name> [--title ...] [--visible ...]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pool = fetch_account_pool(client, ns)
    item = resolve_account_dataset(client, ns, pos[0], pool)
    detail = None
    try:
        detail = fetch_dataset_detail(
            client, item.get("namespace") or ns, item.get("name")
        )
    except MoarkError:
        detail = None
    record = detail if isinstance(detail, dict) and detail else item
    changes = {}
    if getattr(args, "name", None) is not None:
        changes["name"] = args.name
    if getattr(args, "title", None) is not None:
        changes["title"] = args.title
    if getattr(args, "visible", None) is not None:
        changes["visibility"] = hub.visibility_int(args.visible)
    if not changes:
        fail(
            "datasets update: nothing to change "
            "(use --name, --title, --visible)",
            1,
        )
    body = build_dataset_patch(record, changes)
    data = client.request("PATCH", f"/{ns}/datasets", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated dataset #{item.get('id')} ({item.get('name')})")


def cmd_delete(args):
    pos = getattr(args, "datasets_ref", None) or []
    if not pos:
        fail("usage: moark datasets delete <id|name> [...] [-y]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pool = fetch_account_pool(client, ns)
    targets = [resolve_account_dataset(client, ns, ref, pool) for ref in pos]
    labels = [
        f"dataset #{item.get('id')} ({hub.dataset_ref_of(item)})"
        for item in targets
    ]
    hub.confirm_delete(labels, getattr(args, "yes", False))
    results = []
    for item in targets:
        result = client.request(
            "DELETE", f"/{ns}/datasets", query={"id": item.get("id")}
        )
        results.append({
            "id": item.get("id"), "name": item.get("name"), "deleted": result,
        })
        if not getattr(args, "json", False):
            print(f"deleted dataset #{item.get('id')} ({item.get('name')})")
    if getattr(args, "json", False):
        print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_tags(args):
    pos = getattr(args, "datasets_ref", None) or []
    if not pos:
        fail("usage: moark datasets tags <namespace/name> [set <tag-id> ...]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_dataset_ref(client, ns, pos[0])
    rest = list(pos[1:])
    if rest and str(rest[0]).lower() in ("set", "reset"):
        ids = hub.parse_id_or_text_tokens(rest[1:])
        if not ids:
            fail("usage: moark datasets tags <ref> set <tag-id> [...]", 1)
        data = client.request(
            "POST", f"/{ns_part}/dataset/{name}/tags", body=ids
        )
        if getattr(args, "json", False):
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"updated tags for {ns_part}/{name}")
        return
    data = client.request("GET", f"/{ns_part}/dataset/{name}/tags")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_tags(data, empty="no tags")


def cmd_models_rel(args):
    pos = getattr(args, "datasets_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark datasets models <namespace/name>", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_dataset_ref(client, ns, pos[0])
    data = client.request("GET", f"/{ns_part}/dataset/{name}/models")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, _total = hub.list_items(data, "items")
    hub.render_models(items, empty="no models")


def cmd_apps(args):
    pos = getattr(args, "datasets_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark datasets apps <namespace/name>", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_dataset_ref(client, ns, pos[0])
    data = client.request("GET", f"/{ns_part}/dataset/{name}/apps")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, _total = hub.list_items(data, "items")
    hub.render_records(items, empty="no apps")


def cmd_eval(args):
    pos = getattr(args, "datasets_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark datasets eval <namespace/name> [--support]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_dataset_ref(client, ns, pos[0])
    path = f"/{ns_part}/dataset/{name}/evaluation"
    if getattr(args, "support", False):
        path += "/support"
    data = client.request("GET", path)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if data is None or data == [] or data == {}:
        print("no evaluation data")
        return
    hub.render_records(data)
