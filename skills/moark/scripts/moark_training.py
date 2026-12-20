"""Model fine-tuning commands: task CRUD, datasets, logs and checkpoints."""
import json

import moark_hub as hub
from moark_api import MoarkError, build_client, fail, namespace_of
from moark_util import fmt_ms

TRAINING_STATUSES = (
    "PREPARING", "PAY_PENDING", "QUEUED", "ENV_PREPARE",
    "ENV_PREPARE_ERROR", "TRAINING", "PAUSED", "DONE", "ERROR", "STOOPED",
)
TRAINING_TYPES = (
    "z_image_lora", "z_image_lora_dreambooth", "flux_lora",
    "flux_lora_dreambooth", "sdxl_lora", "sdxl_lora_dreambooth",
    "qwen_image_lora", "qwen_image_lora_dreambooth", "lmm_sft", "llm_grpo",
)
PROCESS_STATUSES = (
    "INITIALIZED", "NOT_START", "QUEUED", "DATA_ERROR",
    "PROCESSING", "ERROR", "DONE",
)


# ---------------------------------------------------------------- parsing ---
def parse_training_status(raw):
    text = str(raw or "").strip().upper()
    if text not in TRAINING_STATUSES:
        fail(
            f"unknown training status '{raw}' "
            f"(use {', '.join(TRAINING_STATUSES)})",
            1,
        )
    return text


def parse_training_type(raw):
    if raw is None or str(raw).strip() == "":
        return None
    text = str(raw).strip()
    if text not in TRAINING_TYPES:
        fail(
            f"unknown training type '{raw}' "
            f"(use {', '.join(TRAINING_TYPES)})",
            1,
        )
    return text


def parse_task_ref(raw):
    text = str(raw or "").strip()
    if not text:
        fail("training task reference cannot be empty", 1)
    return int(text) if text.isdigit() else text


def lora_parent_path(base_model):
    text = str(base_model or "").strip().rstrip("/")
    if not text:
        fail("--base-model is required for lora checkpoint models", 1)
    return "hf-models/" + text.split("/")[-1]


# ---------------------------------------------------------------- payloads ---
def build_training_create_body(name, task_type=None, compute_id=""):
    if not name:
        fail("usage: moark training create <name> [--type image_generate]", 1)
    return {
        "name": str(name),
        "type": str(task_type or "image_generate"),
        "compute_id": str(compute_id or ""),
    }


def build_training_update_body(base_model=None, training_type=None,
                               instance_prompt=None, step=None, category=None,
                               params=None, dataset_params=None):
    merged = dict(params or {})
    if step is not None:
        merged["step"] = int(step)
    elif "step" not in merged:
        merged["step"] = 1
    if category:
        merged["category"] = str(category)
    elif "category" not in merged:
        merged["category"] = "image_generate"
    if training_type:
        merged["training_type"] = parse_training_type(training_type)
    if base_model:
        merged["base_model_path"] = str(base_model)
    if instance_prompt is not None:
        merged["instance_prompt"] = str(instance_prompt)
    body = {"params": json.dumps(merged, ensure_ascii=False)}
    if base_model:
        body["base_model_path"] = str(base_model)
    if merged.get("category"):
        body["type"] = merged.get("category")
    if dataset_params is not None:
        if isinstance(dataset_params, str):
            dataset_params = hub.parse_json_text(dataset_params, "dataset params")
        body["dataset_params"] = json.dumps(dataset_params, ensure_ascii=False)
    return body


def build_checkpoint_body(project, title=None, visible=None, license=None,
                          base_model=None, with_model=False):
    if not project:
        fail(
            "usage: moark training save-checkpoint-model <task> <checkpoint> "
            "<project> --title ... --base-model ...",
            1,
        )
    body = {
        "project": str(project),
        "title": str(title or project),
        "visible": hub.visibility_name(visible, "private"),
        "license": license or "apache-2.0",
    }
    if with_model:
        body["model_type"] = "lora"
        body["parent_model_path"] = lora_parent_path(base_model)
    return body


# --------------------------------------------------------------- fetching ---
def fetch_trainings(client, ns, query):
    data = client.request("GET", f"/{ns}/training", query=query)
    return hub.list_items(data, "items")


def get_training(client, ns, task_id):
    return client.request("GET", f"/{ns}/training/{task_id}")


def resolve_training_id(client, ns, ref):
    text = str(ref or "").strip()
    if text.isdigit():
        return int(text)
    items, _total = fetch_trainings(client, ns, {"page": 1, "size": 100})
    exact = [
        item for item in items
        if item.get("name") == text or str(item.get("id")) == text
    ]
    if len(exact) == 1:
        return exact[0].get("id")
    matches = [
        item for item in items
        if str(item.get("name") or "").lower() == text.lower()
    ]
    if len(matches) == 1:
        return matches[0].get("id")
    if len(matches) > 1:
        labels = ", ".join(f"#{i.get('id')}:{i.get('name')}" for i in matches)
        fail(f"ambiguous training task '{ref}': {labels}", 1)
    fail(f"training task not found: {ref}", 1)
    return None


# ---------------------------------------------------------------- display ---
def render_training_list(items, empty="no training tasks"):
    hub.render_table(items, [
        ("ID", lambda r: r.get("id") if r.get("id") is not None else "-", 8, True),
        ("NAME", lambda r: r.get("name") or "-", 30, False),
        ("TYPE", lambda r: r.get("type") or "-", 15, False),
        ("STATUS", lambda r: r.get("status") or "-", 16, False),
        ("STEP", lambda r: f"{r.get('step') or 0}/{r.get('total_step') or 0}", 10, True),
        ("CREATED", lambda r: fmt_ms(r.get("created_at")), 16, False),
        ("UPDATED", lambda r: fmt_ms(r.get("updated_at")), 16, False),
    ], empty=empty)


def _render_json_block(label, raw):
    if raw is None or raw == "":
        return
    value = raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError:
            print(f"\n{label}:\n{raw}")
            return
    print(f"\n{label}:")
    print(json.dumps(value, ensure_ascii=False, indent=2))


def render_training_task(task):
    if not isinstance(task, dict):
        print(task)
        return
    hub.render_pairs([
        ("id", task.get("id")),
        ("name", task.get("name")),
        ("type", task.get("type")),
        ("status", task.get("status")),
        ("step", f"{task.get('step') or 0}/{task.get('total_step') or 0}"),
        ("compute_id", task.get("compute_id")),
        ("creator", task.get("creator")),
        ("base_model_id", task.get("base_model_id")),
        ("output_model_id", task.get("output_model_id")),
        ("created_at", fmt_ms(task.get("created_at"))),
        ("updated_at", fmt_ms(task.get("updated_at"))),
        ("forecast_steps", task.get("forecast_steps")),
        ("forecast_minutes", task.get("forecast_minutes")),
        ("forecast_amount", task.get("forecast_amount")),
    ])
    _render_json_block("params", task.get("params"))
    _render_json_block("dataset_params", task.get("dataset_params"))


def render_training_token(token):
    token = token if isinstance(token, dict) else {}
    hub.render_pairs([
        ("ak", token.get("ak")),
        ("sk", token.get("sk")),
        ("endpoint", token.get("endpoint") or token.get("endpoint")),
        ("bucket", token.get("bucket")),
        ("prefix", token.get("prefix")),
        ("path", token.get("path")),
        ("session_token", token.get("session_token")),
    ])


def render_training_log(data):
    payload = data
    if isinstance(data, dict) and "data" in data:
        payload = data.get("data")
    if isinstance(payload, str):
        print(payload)
        return
    if isinstance(payload, list):
        for entry in payload:
            if isinstance(entry, dict):
                line = (
                    entry.get("line") or entry.get("message")
                    or entry.get("log") or json.dumps(entry, ensure_ascii=False)
                )
                print(str(line).rstrip("\n"))
            else:
                print(str(entry).rstrip("\n"))
        return
    if isinstance(payload, dict):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if payload is not None:
        print(str(payload))


# --------------------------------------------------------------- commands ---
def cmd_training(args):
    action = (getattr(args, "training_cmd", None) or "list").lower()
    handlers = {
        "list": cmd_list, "ls": cmd_list,
        "show": cmd_show, "info": cmd_show,
        "create": cmd_create, "new": cmd_create,
        "update": cmd_update, "edit": cmd_update,
        "delete": cmd_delete, "rm": cmd_delete,
        "set-status": cmd_set_status, "status": cmd_set_status,
        "token": cmd_token,
        "log": cmd_log,
        "checkpoints": cmd_checkpoints,
        "save-checkpoint": cmd_save_checkpoint,
        "save-checkpoint-model": cmd_save_checkpoint,
        "images": cmd_images,
        "image": cmd_image,
        "image-update": cmd_image_upadate,
        "image-caption": cmd_image_caption,
        "image-append-captions": cmd_image_append,
        "image-process": cmd_image_process,
        "image-process-result": cmd_image_process_result,
        "texts": cmd_texts,
        "text-add": cmd_text_add,
        "text-delete": cmd_text_delette,
        "text-process": cmd_text_process,
        "text-process-result": cmd_text_process_result,
        "swanlab": cmd_swanlab,
    }
    handler = handlers.get(action)
    if handler is None:
        fail(f"unknown training action: {action}", 1)
    return handler(args)


def _setup(args):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    return client, ns


def _task_id(args, client, ns, index=0):
    pos = getattr(args, "training_ref", None) or []
    if len(pos) <= index:
        fail("training action needs a task id/name", 1)
    return resolve_training_id(client, ns, pos[index])


def cmd_list(args):
    client, ns = _setup(args)
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    query = {"page": page, "size": size}
    creator = getattr(args, "creator", None)
    if creator is not None:
        query["creator"] = creator
    items, total = fetch_trainings(client, ns, query)
    if getattr(args, "json", False):
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    render_training_list(items, empty=f"no training tasks in {ns}")
    hub.render_footer(len(items), total, page, size, "training tasks")


def cmd_show(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    task = get_training(client, ns, task_id)
    if getattr(args, "json", False):
        print(json.dumps(task, ensure_ascii=False, indent=2))
        return
    render_training_task(task)


def cmd_create(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    name = getattr(args, "name", None) or (pos[0] if pos else None)
    body = build_training_create_body(
        name, getattr(args, "type", None), getattr(args, "compute_id", "")
    )
    data = client.request("POST", f"/{ns}/training", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    res = hub.unwrap_result(data)
    task_id = res.get("id") if isinstance(res, dict) else None
    print(f"created training task #{task_id} ({name})")


def cmd_update(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    params = hub.parse_json_text(
        getattr(args, "params_json", None), "--params-json"
    )
    if params is not None and not isinstance(params, dict):
        fail("--params-json must be a JSON object", 1)
    dataset_params = hub.parse_json_text(
        getattr(args, "dataset_params_json", None), "--dataset-params-json"
    )
    flags = [
        getattr(args, "base_model", None),
        getattr(args, "training_type", None),
        getattr(args, "instance_prompt", None),
        getattr(args, "params_json", None),
        getattr(args, "dataset_params_json", None),
        getattr(args, "step", None),
        getattr(args, "category", None),
    ]
    if not any(value is not None for value in flags):
        fail(
            "training update: nothing to change (use --base-model, "
            "--training-type, --instance-prompt, --params-json, ...)",
            1,
        )
    body = build_training_update_body(
        base_model=getattr(args, "base_model", None),
        training_type=getattr(args, "training_type", None),
        instance_prompt=getattr(args, "instance_prompt", None),
        step=getattr(args, "step", None),
        category=getattr(args, "category", None),
        params=params,
        dataset_params=dataset_params,
    )
    data = client.request("POST", f"/{ns}/training/{task_id}", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated training task #{task_id}")


def cmd_delete(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail("usage: moark training delete <task-id|name> [...] [-y]", 1)
    task_ids = [resolve_training_id(client, ns, ref) for ref in pos]
    hub.confirm_delete(
        [f"training task #{task_id}" for task_id in task_ids],
        getattr(args, "yes", False),
    )
    results = []
    for task_id in task_ids:
        result = client.request("DELETE", f"/{ns}/training/{task_id}")
        results.append({"id": task_id, "deleted": result})
        if not getattr(args, "json", False):
            print(f"deleted training task #{task_id}")
    if getattr(args, "json", False):
        print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_set_status(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail("usage: moark training set-status <task-id|name> <STATUS>", 1)
    task_id = resolve_training_id(client, ns, pos[0])
    raw_status = pos[1] if len(pos) > 1 else getattr(args, "status", None)
    if raw_status is None:
        fail(
            "usage: moark training set-status <task-id|name> <STATUS> "
            f"(use {', '.join(TRAINING_STATUSES)})",
            1,
        )
    status = parse_training_status(raw_status)
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/update-status",
        body={"status": status},
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"training task #{task_id} status -> {status}")


def cmd_token(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    data = client.request("GET", f"/{ns}/training/{task_id}/token")
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    render_training_token(hub.unwrap_result(data))


def cmd_log(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    tail = int(getattr(args, "tail", 100) or 100)
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/log", body={"tail": tail}
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    render_training_log(data)


def _render_page(args, client, ns, path, label, empty):
    page = int(getattr(args, "page", 1) or 1)
    size = int(getattr(args, "size", 20) or 20)
    data = client.request("GET", f"/{ns}/training/{path}", query={
        "page": page, "size": size,
    })
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items, total = hub.list_items(data, "items")
    hub.render_records(items, empty=empty)
    hub.render_footer(len(items), total, page, size, label)


def cmd_checkpoints(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    _render_page(args, client, ns, f"{task_id}/checkpoint",
                 "checkpoints", "no checkpoints")


def cmd_images(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    _render_page(args, client, ns, f"{task_id}/image",
                 "images", "no images")


def cmd_image(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if len(pos) < 2:
        fail("usage: moark training image <task-id> <image-id>", 1)
    task_id = resolve_training_id(client, ns, pos[0])
    data = client.request(
        "GET", f"/{ns}/training/{task_id}/image/{pos[1]}"
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_records(data, empty="no image")


def cmd_save_checkpoint(args):
    client, ns = _setup(args)
    action = (getattr(args, "training_cmd", None) or "").lower()
    pos = getattr(args, "training_ref", None) or []
    if len(pos) < 3:
        fail(
            "usage: moark training save-checkpoint-model <task> <checkpoint> "
            "<project> [--title ...] [--base-model ...]",
            1,
        )
    task_id = resolve_training_id(client, ns, pos[0])
    checkpoint = pos[1]
    project = pos[2]
    title = getattr(args, "title", None) or (pos[3] if len(pos) > 3 else None)
    with_model = action == "save-checkpoint-model"
    body = build_checkpoint_body(
        project,
        title=title,
        visible=getattr(args, "visible", None),
        license=getattr(args, "license", None),
        base_model=getattr(args, "base_model", None),
        with_model=with_model,
    )
    path = (
        f"/{ns}/training/{task_id}/checkpoint/{checkpoint}/save-with-model"
        if with_model
        else f"/{ns}/training/{task_id}/checkpoint/{checkpoint}/save"
    )
    data = client.request("POST", path, body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"saved checkpoint {checkpoint} for training task #{task_id}")


def cmd_image_upadate(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail("usage: moark training image-update <task-id> --body-json <json>", 1)
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "image body")
    data = client.request("POST", f"/{ns}/training/{task_id}/image", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated training task #{task_id} images")


def cmd_image_caption(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if len(pos) < 2:
        fail(
            "usage: moark training image-caption <task-id> <image-id> "
            "--caption <text>",
            1,
        )
    task_id = resolve_training_id(client, ns, pos[0])
    body = None
    if getattr(args, "body_json", None) is not None or getattr(args, "body_file", None):
        body = hub.generic_body(args, (), "caption body")
    else:
        caption = getattr(args, "caption", None)
        if caption is None:
            fail("image-caption needs --caption <text> or --body-json <json>", 1)
        body = {"captions": caption}
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/image/{pos[1]}", body=body
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated caption for image {pos[1]} of task #{task_id}")


def cmd_image_append(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail(
            "usage: moark training image-append-captions <task-id> "
            "[--body-json <json>] [tag ...]",
            1,
        )
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "captions body")
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/image/append-captions", body=body
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"appended captions to task #{task_id}")


def cmd_image_process(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail(
            "usage: moark training image-process <task-id> [--body-json <json>]",
            1,
        )
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "image process body")
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/image/process", body=body
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"started image process for task #{task_id}")


def cmd_image_process_result(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    data = client.request(
        "GET", f"/{ns}/training/{task_id}/image/process-result"
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_records(data, empty="no image processing result")


def cmd_texts(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    _render_page(args, client, ns, f"{task_id}/text",
                 "text files", "no text files")


def cmd_text_add(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail("usage: moark training text-add <task-id> --body-json <json>", 1)
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "text body")
    data = client.request("POST", f"/{ns}/training/{task_id}/text", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"updated text dataset for task #{task_id}")


def cmd_text_delette(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail("usage: moark training text-delete <task-id> --body-json <json>", 1)
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "text body")
    data = client.request("DELETE", f"/{ns}/training/{task_id}/text", body=body)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"deleted text file from task #{task_id}")


def cmd_text_process(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail(
            "usage: moark training text-process <task-id> [--body-json <json>]",
            1,
        )
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "text process body")
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/text/process", body=body
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"started text process for task #{task_id}")


def cmd_text_process_result(args):
    client, ns = _setup(args)
    task_id = _task_id(args, client, ns)
    data = client.request(
        "GET", f"/{ns}/training/{task_id}/text/process-result"
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    hub.render_records(data, empty="no text processing result")


def cmd_swanlab(args):
    client, ns = _setup(args)
    pos = getattr(args, "training_ref", None) or []
    if not pos:
        fail("usage: moark training swanlab <task-id> --body-json <json>", 1)
    task_id = resolve_training_id(client, ns, pos[0])
    body = hub.generic_body(args, pos[1:], "swanlab body")
    data = client.request(
        "POST", f"/{ns}/training/{task_id}/third-party/swanlab-result",
        body=body,
    )
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"posted swanlab result for task #{task_id}")
