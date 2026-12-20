"""API workflow (pipeline) commands: list, show, CRUD, draft, publish, logs."""
import json

import moark_hub as hub
from moark_api import MoarkError, build_client, fail, namespace_of
from moark_util import fmt_ms


# --------------------------------------------------------------- fetching ---
def fetch_workflows(client, ns, query):
    data = client.request("GET", f"/{ns}/workflows", query=query)
    return hub.list_items(data, "items")


def fetch_workflow_pool(client, ns):
    items, _total = fetch_workflows(client, ns, {"page": 1, "size": 100})
    return items


def fetch_draft(client, ns, ident):
    return client.request("GET", f"/{ns}/workflows/{ident}/draft")


def fetch_publish(client, ns, ident):
    return client.request("GET", f"/{ns}/workflows/{ident}/publish")


def resolve_workflow(client, ns, ref, pool=None):
    text = str(ref or "").strip()
    if not text:
        fail("workflow reference cannot be empty", 1)
    items = pool if pool is not None else fetch_workflow_pool(client, ns)
    for item in items:
        if item.get("ident") == text:
            return item
    for item in items:
        if str(item.get("id")) == text:
            return item
    for item in items:
        if item.get("name") == text:
            return item
    lower = text.lower()
    matches = [
        item for item in items
        if str(item.get("name") or "").lower() == lower
    ]
    if len(matches) == 1:
        return matches[0]
    if matches:
        labels = ", ".join(
            f"{i.get('ident')}:{i.get('name')}" for i in matches
        )
        fail(f"ambiguous workflow '{ref}': {labels}", 1)
    fail(
        f"workflow not found in namespace {ns}: {ref} "
        "(use an ident, or see `moark workflows list`)",
        1,
    )
    return None


# ---------------------------------------------------------------- payloads ---
def build_workflow_create_body(name, description=None):
    if not name:
        fail(
            "usage: moark workflows create <name> [--description <text>]",
            1,
        )
    return {
        "name": str(name),
        "description": str(description or ""),
    }


def build_workflow_update_body(name=None, description=None, current_name=None):
    body = {}
    chosen = name if name is not None else current_name
    if chosen is not None:
        body["name"] = str(chosen)
    if description is not None:
        body["description"] = str(description)
    if not body:
        fail(
            "workflows update: nothing to change "
            "(use --name or --description)",
            1,
        )
    return body


def build_draft_body(args, rest=()):
    """Build a draft body with nodes and edges from flags or a JSON file."""
    body_json = getattr(args, "body_json", None)
    body_file = getattr(args, "body_file", None)
    definition = None
    if body_file:
        definition = hub.read_json_file(body_file, "--body-file")
    elif body_json is not None:
        definition = hub.parse_json_text(body_json, "--body-json")
    elif rest:
        first = str(rest[0])
        if first.startswith("{") or first.startswith("["):
            definition = hub.parse_json_text(" ".join(str(r) for r in rest))
        else:
            definition = hub.read_json_file(first, "draft file")
    nodes_json = getattr(args, "nodes_json", None)
    edges_json = getattr(args, "edges_json", None)
    if definition is None and (
        nodes_json is not None or edges_json is not None
    ):
        definition = {}
        if nodes_json is not None:
            definition["nodes"] = hub.parse_json_text(
                nodes_json, "--nodes-json"
            )
        if edges_json is not None:
            definition["edges"] = hub.parse_json_text(
                edges_json, "--edges-json"
            )
    if not isinstance(definition, dict):
        fail(
            "draft needs a JSON object with nodes and edges "
            "(use --body-file <file> or --nodes-json/--edges-json)",
            1,
        )
    if "definition" in definition and isinstance(definition["definition"], dict):
        definition = definition["definition"]
    return {
        "edges": definition.get("edges", []),
        "nodes": definition.get("nodes", []),
    }


# ---------------------------------------------------------------- display ---
def render_workflow_list(items, empty="no workflows"):
    hub.render_table(items, [
        ("ID", lambda r: r.get("id") if r.get("id") is not None else "-", 8, True),
        ("IDENT", lambda r: r.get("ident") or "-", 26, False),
        ("NAME", lambda r: r.get("name") or "-", 24, False),
        ("DESCRIPTION", lambda r: r.get("description") or "-", 40, False),
        ("CREATED", lambda r: fmt_ms(r.get("created_at")), 16, False),
        ("UPDATED", lambda r: fmt_ms(r.get("updated_at")), 16, False),
    ], empty=empty)


def node_summary(node):
    if not isinstance(node, dict):
        return str(node)
    ntype = node.get("type") or node.get("node_type") or "?"
    raw_id = node.get("id")
    if raw_id is None:
        raw_id = node.get("node_id")
    nid = "-" if raw_id is None else raw_id
    name = node.get("name") or node.get("title") or ""
    model = node.get("model")
    mname = model.get("name") if isinstance(model, dict) else (
        node.get("operation_id") and "" or ""
    )
    parts = [str(ntype), str(nid)]
    if name:
        parts.append(str(name))
    if mname:
        parts.append(str(mname))
    if node.get("operation_id") not in (None, "", 0, "0"):
        parts.append(f"op:{node.get('operation_id')}")
    return " ".join(parts)


def render_draft(draft):
    if not isinstance(draft, dict):
        print(json.dumps(draft, ensure_ascii=False, indent=2))
        return
    hub.render_pairs([
        ("ident", draft.get("ident")),
        ("name", draft.get("name")),
        ("current_version_id", draft.get("current_version_id")),
        ("updated_at", fmt_ms(draft.get("updated_at"))),
    ])
    definition = draft.get("definition")
    if isinstance(definition, str):
        try:
            definition = json.loads(definition)
        except ValueError:
            print("\ndefinition:")
            print(definition)
            return
    if isinstance(definition, dict):
        nodes = definition.get("nodes") or []
        edges = definition.get("edges") or []
        print(f"\nnodes: {len(nodes)}")
        for node in nodes:
            print("  " + node_summary(node))
        print(f"\nedges: {len(edges)}")
        for edge in edges[:20]:
            if isinstance(edge, dict):
                raw_src = edge.get("source")
                if raw_src is None:
                    raw_src = edge.get("from")
                if raw_src is None:
                    raw_src = edge.get("source_id")
                src = "-" if raw_src is None else raw_src
                raw_dst = edge.get("target")
                if raw_dst is None:
                    raw_dst = edge.get("to")
                if raw_dst is None:
                    raw_dst = edge.get("target_id")
                dst = "-" if raw_dst is None else raw_dst
                print(f"  {src} -> {dst}")
            else:
                print(f"  {edge}")
        if len(edges) > 20:
            print(f"  ... {len(edges) - 20} more")
    else:
        definition = draft.get("definition")
        if definition not in (None, ""):
            print("\ndefinition:")
            print(json.dumps(definition, ensure_ascii=False, indent=2))


def render_param_templates(data, empty="no param templates"):
    if not isinstance(data, list) or not data:
        if data in (None, [], {}):
            print(empty)
        else:
            hub.render_records(data, empty=empty)
        return
    hub.render_table(data, [
        ("ID", lambda r: r.get("id") if r.get("id") is not None else "-", 6, True),
        ("OPERATION", lambda r: r.get("operation_id") if r.get("operation_id") is not None else "-", 9, True),
        ("PATH", lambda r: r.get("path") or "-", 30, False),
        ("MODEL", lambda r: r.get("model") or "-", 20, False),
        ("CONTENT", lambda r: r.get("content_type") or "-", 16, False),
    ], empty=empty)


# --------------------------------------------------------------- commands ---
def cmd_workflows(args):
    action = (getattr(args, "workflows_cmd", None) or "list").lower()
    handlers = {
        "list": cmd_list, "ls": cmd_list,
        "show": cmd_show, "info": cmd_show,
        "create": cmd_create, "new": cmd_create,
        "update": cmd_update, "edit": cmd_update,
        "delete": cmd_delete, "rm": cmd_delete,
        "draft": cmd_draft, "save-draft": cmd_save_draft,
        "publish": cmd_publish,
        "historys": cmd_historys, "history": cmd_historys,
        "logs": cmd_logs, "log": cmd_logs,
        "node-execution": cmd_node_execution,
        "demo": cmd_demo,
        "param-templates": cmd_param_templates,
        "param-template": cmd_param_template,
        "delete-version": cmd_delete_version,
    }
    handler = handlers.get(action)
    if handler is None:
        fail(
            f"unknown workflows action: {action} "
            "(use list/show/create/update/delete/draft/save-draft/publish/"
            "historys/logs/node-execution/demo/param-templates)",
            1,
        )
    return handler(args)


def _setup(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    return client, ns


def _refs(args):
    return getattr(args, "workflow_ref", None) or []


def cmd_list(args):
    client, ns = _setup(args)
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    query = {"page": page, "size": size}
    creator = getattr(args, "creator", None)
    if creator is not None:
        query["creator"] = creator
    items, total = fetch_workflows(client, ns, query)
    if getattr(args, "json", False):
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    render_workflow_list(items, empty=f"no workflows in {ns}")
    hub.render_footer(len(items), total, page, size, "workflows")


def cmd_show(args):
    refs = _refs(args)
    if len(refs) != 1:
        fail("usage: moark workflows show <ident|id|name>", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    draft = None
    try:
        draft = fetch_draft(client, ns, item.get("ident"))
    except MoarkError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"workflow": item, "draft_error": str(exc)},
                             ensure_ascii=False, indent=2))
            return
        render_workflow_list([item])
        print(f"\ncannot read draft: {exc}")
        return
    if getattr(args, "json", False):
        print(json.dumps({"workflow": item, "draft": draft},
                         ensure_ascii=False, indent=2))
        return
    render_workflow_list([item])
    print("")
    render_draft(draft if isinstance(draft, dict) else item)


def cmd_create(args):
    client, ns = _setup(args)
    refs = _refs(args)
    name = (
        getattr(args, "name", None)
        or (refs[0] if refs else None)
    )
    description = getattr(args, "description", None)
    if description is None and len(refs) > 1:
        description = " ".join(str(r) for r in refs[1:])
    body = build_workflow_create_body(name, description)
    data = client.request("POST", f"/{ns}/workflows", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    res = hub.unwrap_result(data)
    if isinstance(res, dict) and res.get("ident"):
        print(f"created workflow {res.get('ident')} ({res.get('name') or name})")
        if res.get("id") is not None:
            print(f"id: {res.get('id')}")
    else:
        print(f"created workflow ({name}) -> {json.dumps(data, ensure_ascii=False)}")


def cmd_update(args):
    refs = _refs(args)
    if len(refs) != 1:
        fail("usage: moark workflows update <ident> [--name ...] [--description ...]", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    body = build_workflow_update_body(
        getattr(args, "name", None),
        getattr(args, "description", None),
        current_name=item.get("name"),
    )
    data = client.request(
        "PUT", f"/{ns}/workflows/{item.get('ident')}", body=body
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated workflow {item.get('ident')} ({item.get('name')})")


def cmd_delete(args):
    refs = _refs(args)
    if not refs:
        fail("usage: moark workflows delete <ident> [...] [-y]", 1)
    client, ns = _setup(args)
    pool = fetch_workflow_pool(client, ns)
    targets = [resolve_workflow(client, ns, ref, pool) for ref in refs]
    labels = [
        f"workflow {item.get('ident')} ({item.get('name')})"
        for item in targets
    ]
    hub.confirm_delete(labels, getattr(args, "yes", False))
    results = []
    for item in targets:
        result = client.request(
            "DELETE", f"/{ns}/workflows/{item.get('ident')}"
        )
        results.append({
            "ident": item.get("ident"),
            "name": item.get("name"),
            "deleted": result,
        })
        if not getattr(args, "json", False):
            print(f"deleted workflow {item.get('ident')} ({item.get('name')})")
    if getattr(args, "json", False):
        print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_draft(args):
    refs = _refs(args)
    if len(refs) != 1:
        fail("usage: moark workflows draft <ident>", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    data = fetch_draft(client, ns, item.get("ident"))
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    render_draft(data)


def cmd_save_draft(args):
    refs = _refs(args)
    if not refs:
        fail(
            "usage: moark workflows save-draft <ident> "
            "--body-file <json> | --nodes-json <json> --edges-json <json>",
            1,
        )
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    body = build_draft_body(args, refs[1:])
    data = client.request(
        "POST", f"/{ns}/workflows/{item.get('ident')}/draft", body=body
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(
        f"saved draft for workflow {item.get('ident')} "
        f"({len(body.get('nodes') or [])} nodes, {len(body.get('edges') or [])} edges)"
    )


def cmd_publish(args):
    refs = _refs(args)
    if len(refs) != 1:
        fail("usage: moark workflows publish <ident>", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    if getattr(args, "status", False):
        data = fetch_publish(client, ns, item.get("ident"))
    else:
        data = client.request(
            "POST", f"/{ns}/workflows/{item.get('ident')}/publish"
        )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if getattr(args, "status", False):
        if isinstance(data, dict):
            hub.render_pairs([
                ("id", data.get("id")),
                ("ident", data.get("ident")),
                ("name", data.get("name")),
                ("description", data.get("description")),
                ("current_version_id", data.get("current_version_id")),
                ("created_by", data.get("created_by")),
            ])
            render_draft(data)
        else:
            hub.render_records(data, empty="not published")
    else:
        print(f"published workflow {item.get('ident')} ({item.get('name')})")


def _simple_get(args, suffix, label):
    refs = _refs(args)
    if len(refs) != 1:
        fail(f"usage: moark workflows {label} <ident>", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    data = client.request("GET", f"/{ns}/workflows/{item.get('ident')}/{suffix}")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, _total = hub.list_items(data, "items")
    hub.render_records(items, empty=f"no {label}")


def cmd_historys(args):
    _simple_get(args, "historys", "historys")


def cmd_logs(args):
    client, ns = _setup(args)
    refs = _refs(args)
    if not refs:
        fail("usage: moark workflows logs <ident> [log-id]", 1)
    item = resolve_workflow(client, ns, refs[0])
    if len(refs) > 1:
        data = client.request(
            "GET", f"/{ns}/workflows/{item.get('ident')}/logs/{refs[1]}"
        )
        if getattr(args, "json", False):
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        hub.render_records(data, empty="no log")
        return
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    data = client.request(
        "GET", f"/{ns}/workflows/{item.get('ident')}/logs",
        query={"page": page, "size": size},
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, total = hub.list_items(data, "items")
    hub.render_records(items, empty="no logs")
    hub.render_footer(len(items), total, page, size, "logs")


def cmd_node_execution(args):
    refs = _refs(args)
    if len(refs) != 2:
        fail("usage: moark workflows node-execution <ident> <node-id>", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    data = client.request(
        "GET",
        f"/{ns}/workflows/{item.get('ident')}/node-executions/{refs[1]}",
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_records(data, empty="no node execution")


def cmd_demo(args):
    client, _cfg, _source = build_client(args)
    data = client.request("GET", "/workflows/demo")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items = data if isinstance(data, list) else hub.list_items(data, "items")[0]
    hub.render_table(items, [
        ("NAME", lambda r: r.get("name") or "-", 30, False),
        ("NODES", lambda r: len(
            (r.get("definition") or {}).get("nodes") or []
            if isinstance(r.get("definition"), dict) else []
        ), 7, True),
    ], empty="no demo workflows")


def _template_query(args):
    path = getattr(args, "path", None)
    operation_id = getattr(args, "operation_id", None)
    model = getattr(args, "model", None)
    if path is None or operation_id is None:
        fail(
            "usage: moark workflows param-templates --path <path> "
            "--operation-id <id> [--model <name>]",
            1,
        )
    return {
        "path": path,
        "operation_id": operation_id,
        "model": model or "",
    }


def cmd_param_templates(args):
    client, _cfg, _source = build_client(args)
    query = _template_query(args)
    data = client.request("GET", "/workflows/param-templates", query=query)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    render_param_templates(data)


def cmd_param_template(args):
    refs = _refs(args)
    if len(refs) != 1:
        fail("usage: moark workflows param-template <template-id>", 1)
    client, _cfg, _source = build_client(args)
    data = client.request("GET", f"/workflows/param-templates/{refs[0]}")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_pairs([
        ("id", data.get("id") if isinstance(data, dict) else None),
        ("operation_id", data.get("operation_id") if isinstance(data, dict) else None),
        ("path", data.get("path") if isinstance(data, dict) else None),
        ("model", data.get("model") if isinstance(data, dict) else None),
        ("content_type", data.get("content_type") if isinstance(data, dict) else None),
    ])
    for key in ("output_template", "stream_template"):
        value = data.get(key) if isinstance(data, dict) else None
        if value:
            print(f"\n{key}:")
            print(value if isinstance(value, str)
                  else json.dumps(value, ensure_ascii=False, indent=2))


def cmd_delete_version(args):
    refs = _refs(args)
    if len(refs) != 2:
        fail("usage: moark workflows delete-version <ident> <version> [-y]", 1)
    client, ns = _setup(args)
    item = resolve_workflow(client, ns, refs[0])
    hub.confirm_delete(
        [f"version {refs[1]} of workflow {item.get('ident')}"],
        getattr(args, "yes", False),
    )
    data = client.request(
        "DELETE", f"/{ns}/workflows/{item.get('ident')}/versions/{refs[1]}"
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"deleted version {refs[1]} of workflow {item.get('ident')}")
