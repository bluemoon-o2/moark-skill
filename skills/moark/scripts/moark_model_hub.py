"""Model hub commands: marketplace, account models, CRUD, tags and relations."""
import json

import moark_hub as hub
import moark_models as pricing
from moark_api import MoarkError, build_client, fail, namespace_of
from moark_util import fmt_ms

MODEL_PATCH_FIELDS = (
    "id", "user_id", "namespace_id", "name", "visibility", "downloads",
    "likes", "created_at", "updated_at", "organization_id",
    "readme_updated_at", "parent_id", "level", "score", "inference_switch",
)


# --------------------------------------------------------------- fetching ---
def fetch_market_models(client, query):
    data = client.request("GET", "/models", query=query)
    return hub.list_items(data, "models")


def fetch_account_models(client, ns, query):
    data = client.request("GET", f"/{ns}/models", query=query)
    return hub.list_items(data, "items")


def fetch_model_detail(client, ns, name):
    return client.request("GET", f"/{ns}/model/{name}")


def fetch_account_pool(client, ns):
    items, _total = fetch_account_models(client, ns, {"page": 1, "size": 100})
    return items


def resolve_model_ref(client, ns, ref, account_items=None):
    """Resolve a model ref into (namespace, name)."""
    ns_part, name = hub.split_ref(ref)
    if ns_part:
        return ns_part, name
    pool = account_items if account_items is not None else fetch_account_pool(client, ns)
    for item in pool:
        if str(item.get("id")) == str(name) or item.get("name") == name:
            item_ns = item.get("namespace") or ns
            return item_ns, item.get("name") or name
    data = client.request(
        "GET", "/models",
        query={"page": 1, "size": 20, "keywords": name},
    )
    found, _total = hub.list_items(data, "models")
    exect = [
        item for item in found
        if str(item.get("id")) == str(name) or item.get("name") == name
    ]
    if len(exect) == 1:
        return exect[0].get("namespace"), exect[0].get("name")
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
        labels = ", ".join(hub.model_ref_of(i) for i in ci[:10])
        fail(f"ambiguous model '{ref}': {labels}", 1)
    fail(
        f"model not found: {ref} "
        "(use namespace/name, or `moark models market <keywords>`)",
        1,
    )
    return None, None


def resolve_account_model(client, ns, ref, account_items=None):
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
        fail(f"ambiguous model '{ref}': {labels}", 1)
    fail(f"model not found in namespace {ns}: {ref}", 1)
    return None


# ---------------------------------------------------------------- payloads ---
def lora_parent_path(base_model):
    text = str(base_model or "").strip().rstrip("/")
    if not text:
        fail("--base-model is required for lora models", 1)
    return "hf-models/" + text.split("/")[-1]


def build_model_create_body(project, title=None, license=None, visible=None,
                            model_type=None, base_model=None, lfs=None):
    if not project:
        fail(
            "usage: moark models create <project> --title <title> "
            "[--license ...] [--visible public|private] [--model-type base|lora]",
            1,
        )
    mtype = (model_type or "base").strip().lower()
    if mtype not in hub.MODEL_TYPES:
        fail(f"invalid model type '{model_type}' (use base or lora)", 1)
    default_license = "apache-2.0" if mtype == "lora" else "none"
    default_visible = "public" if mtype == "lora" else "private"
    body = {
        "project": str(project),
        "title": str(title or project),
        "license": license or default_license,
        "visible": hub.visibility_name(visible, default_visible),
        "model_type": mtype,
    }
    if mtype == "lora":
        body["parent_model_path"] = lora_parent_path(base_model)
        if lfs is not None:
            body["lfs"] = lfs
    return body


def build_model_patch(record, changes=None):
    record = record if isinstance(record, dict) else {}
    if record.get("id") is None:
        fail("cannot update a model without an id", 1)
    base = {
        "id": int(record.get("id")),
        "user_id": int(record.get("user_id") or 0),
        "namespace_id": int(record.get("namespace_id") or 0),
        "name": str(record.get("name") or ""),
        "visibility": hub.visibility_int(record.get("visibility")),
        "downloads": int(record.get("downloads") or 0),
        "likes": int(record.get("likes") or 0),
        "created_at": hub.ms_to_iso(record.get("created_at")) or hub.now_iso(),
        "updated_at": hub.ms_to_iso(record.get("updated_at")) or hub.now_iso(),
        "organization_id": int(record.get("organization_id") or 0),
        "readme_updated_at": (
            hub.ms_to_iso(record.get("readme_updated_at")) or hub.now_iso()
        ),
        "parent_id": int(record.get("parent_id") or 0),
        "level": str(record.get("level") or "normal"),
        "score": float(record.get("score") or 0.0),
        "inference_switch": str(record.get("inference_switch") or "AUTO"),
    }
    for key, value in (changes or {}).items():
        if value is None:
            continue
        if key in ("visibility", "visible"):
            base["visibility"] = hub.visibility_int(value, base["visibility"])
        else:
            base[key] = value
    return base


# ---------------------------------------------------------------- display ---
def render_model_detail(model):
    info = model.get("namespace_info") if isinstance(model.get("namespace_info"), dict) else {}
    ns = model.get("namespace") or info.get("path") or "-"
    ref = f"{ns}/{model.get('name') or '-'}"
    parent = model.get("parent") if isinstance(model.get("parent"), dict) else {}
    pairs = [
        ("id", model.get("id")),
        ("ref", ref),
        ("name", model.get("name")),
        ("model_type", model.get("model_type")),
        ("visibility", hub.visibility_text(model.get("visibility"))),
        ("downloads", model.get("downloads")),
        ("likes", model.get("likes")),
        ("score", model.get("score")),
        ("inference_switch", model.get("inference_switch")),
        ("namespace", info.get("name") and f"{info.get('name')} ({info.get('path')})"),
        ("parent", parent.get("name") and f"{parent.get('namespace')}/{parent.get('name')}"),
        ("mirror_url", model.get("mirror_url")),
        ("href", model.get("href")),
        ("created_at", fmt_ms(model.get("created_at"))),
        ("updated_at", fmt_ms(model.get("updated_at"))),
    ]
    hub.render_pairs(pairs)
    tags = model.get("tags")
    if isinstance(tags, list):
        print("\ntags:")
        hub.render_tags(tags)


def render_eval(data, empty="no evaluation data"):
    if data is None or data == [] or data == {}:
        print(empty)
        return
    hub.render_records(data, empty=empty)


# --------------------------------------------------------------- commands ---
def cmd_models(args):
    action = (getattr(args, "model_cmd", None) or "pricing").lower()
    if action in ("pricing", "price"):
        return pricing.cmd_models(args)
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
    if action == "datasets":
        return cmd_datasets_rel(args)
    if action == "apps":
        return cmd_apps(args)
    if action in ("eval", "evaluation"):
        return cmd_eval(args)
    fail(
        f"unknown models action: {action} "
        "(use pricing/market/list/show/create/update/delete/tags/datasets/apps/eval)",
        1,
    )


def cmd_market(args):
    client, _cfg, _source = build_client(args)
    pos = getattr(args, "model_ref", None) or []
    keywords = getattr(args, "keywords", None) or getattr(args, "search", None)
    if pos and not keywords:
        keywords = " ".join(str(item) for item in pos)
    extra = {
        "keywords": keywords,
        "type": hub.parse_model_type(getattr(args, "type", None)),
        "library": getattr(args, "library", None),
        "language": getattr(args, "language", None),
        "license": getattr(args, "license", None),
        "tag_slug": getattr(args, "tag_slug", None),
    }
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    query = hub.build_list_query(
        page, size, getattr(args, "sort_field", None), extra
    )
    items, total = fetch_market_models(client, query)
    if getattr(args, "json", False):
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    hub.render_models(items, empty="no matching models")
    hub.render_footer(len(items), total, page, size, "models")


def cmd_list(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    query = hub.build_list_query(
        page, size, getattr(args, "sort_field", None),
        {"type": hub.parse_model_type(getattr(args, "type", None))},
    )
    items, total = fetch_account_models(client, ns, query)
    if getattr(args, "json", False):
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    hub.render_models(items, empty=f"no models in {ns}")
    hub.render_footer(len(items), total, page, size, "models")


def cmd_show(args):
    pos = getattr(args, "model_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark models show <namespace/name|name|id>", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = hub.split_ref(pos[0])
    if not ns_part:
        ns_part, name = resolve_model_ref(client, ns, pos[0])
    try:
        detail = fetch_model_detail(client, ns_part, name)
    except MoarkError as exc:
        fail(f"cannot read model {ns_part}/{name}: {exc}", exc.code)
    if not isinstance(detail, dict) or not detail:
        fail(f"model not found: {pos[0]}", 1)
    if getattr(args, "json", False):
        print(json.dumps(detail, ensure_ascii=False, indent=2))
        return
    model = dict(detail)
    if not model.get("namespace"):
        model["namespace"] = ns_part
    render_model_detail(model)


def cmd_create(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pos = getattr(args, "model_ref", None) or []
    project = getattr(args, "project", None) or (pos[0] if pos else None)
    title = getattr(args, "title", None) or (pos[1] if len(pos) > 1 else None)
    lfs = hub.parse_json_text(getattr(args, "lfs_json", None), "--lfs-json")
    body = build_model_create_body(
        project,
        title=title,
        license=getattr(args, "license", None),
        visible=getattr(args, "visible", None),
        model_type=getattr(args, "model_type", None),
        base_model=getattr(args, "base_model", None),
        lfs=lfs,
    )
    data = client.request("POST", f"/{ns}/models", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    res = hub.unwrap_result(data)
    name = res.get("name") if isinstance(res, dict) else None
    print(f"created model {ns}/{name or project}")
    if isinstance(res, dict) and res.get("id") is not None:
        print(f"id: {res.get('id')}")


def cmd_update(args):
    pos = getattr(args, "model_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark models update <id|name> [--name ...] [--visible ...]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pool = fetch_account_pool(client, ns)
    item = resolve_account_model(client, ns, pos[0], pool)
    detail = None
    try:
        detail = fetch_model_detail(
            client, item.get("namespace") or ns, item.get("name")
        )
    except MoarkError:
        detail = None
    record = detail if isinstance(detail, dict) and detail else item
    changes = {}
    if getattr(args, "name", None) is not None:
        changes["name"] = args.name
    if getattr(args, "visible", None) is not None:
        changes["visibility"] = hub.visibility_int(args.visible)
    if getattr(args, "inference_switch", None) is not None:
        changes["inference_switch"] = args.inference_switch
    if not changes:
        fail(
            "models update: nothing to change "
            "(use --name, --visible, --inference-switch)",
            1,
        )
    body = build_model_patch(record, changes)
    data = client.request("PATCH", f"/{ns}/models", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated model #{item.get('id')} ({item.get('name')})")


def cmd_delete(args):
    pos = getattr(args, "model_ref", None) or []
    if not pos:
        fail("usage: moark models delete <id|name> [...] [-y]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    pool = fetch_account_pool(client, ns)
    targets = [resolve_account_model(client, ns, ref, pool) for ref in pos]
    labels = [
        f"model #{item.get('id')} ({hub.model_ref_of(item)})"
        for item in targets
    ]
    hub.confirm_delete(labels, getattr(args, "yes", False))
    results = []
    for item in targets:
        result = client.request(
            "DELETE", f"/{ns}/models", query={"id": item.get("id")}
        )
        results.append({
            "id": item.get("id"), "name": item.get("name"), "deleted": result,
        })
        if not getattr(args, "json", False):
            print(f"deleted model #{item.get('id')} ({item.get('name')})")
    if getattr(args, "json", False):
        print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_tags(args):
    pos = getattr(args, "model_ref", None) or []
    if not pos:
        fail("usage: moark models tags <namespace/name> [set <tag-id> ...]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_model_ref(client, ns, pos[0])
    rest = list(pos[1:])
    if rest and str(rest[0]).lower() in ("set", "reset"):
        ids = hub.parse_id_or_text_tokens(rest[1:])
        if not ids:
            fail("usage: moark models tags <ref> set <tag-id> [...]", 1)
        data = client.request(
            "POST", f"/{ns_part}/model/{name}/tags", body=ids
        )
        if getattr(args, "json", False):
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"updated tags for {ns_part}/{name}")
        return
    data = client.request("GET", f"/{ns_part}/model/{name}/tags")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_tags(data, empty="no tags")


def cmd_datasets_rel(args):
    pos = getattr(args, "model_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark models datasets <namespace/name>", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_model_ref(client, ns, pos[0])
    data = client.request("GET", f"/{ns_part}/model/{name}/datasets")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, _total = hub.list_items(data, "items")
    hub.render_datasets(items, empty="no datasets")


def cmd_apps(args):
    pos = getattr(args, "model_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark models apps <namespace/name>", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_model_ref(client, ns, pos[0])
    data = client.request("GET", f"/{ns_part}/model/{name}/apps")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, _total = hub.list_items(data, "items")
    hub.render_records(items, empty="no apps")


def cmd_eval(args):
    pos = getattr(args, "model_ref", None) or []
    if len(pos) != 1:
        fail("usage: moark models eval <namespace/name> [--support]", 1)
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    ns_part, name = resolve_model_ref(client, ns, pos[0])
    path = f"/{ns_part}/model/{name}/evaluation"
    if getattr(args, "support", False):
        path += "/support"
    data = client.request("GET", path)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    render_eval(data)
