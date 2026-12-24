"""Command handlers for the moark CLI."""
import json
import os
import sys
import time

import jlab
import jlab_ops
from moark_api import (
    Client,
    MoarkError,
    action,
    build_client,
    fail,
    firefox_cookie,
    instance_id,
    jupyter_base_checked,
    jupyter_token,
    aliases_of,
    list_instances,
    load_config,
    namespace_of,
    pick_instance,
    resolve_instance_ref,
    prepare_jlab,
    save_config,
    wait_status,
)
from moark_util import (
    DEFAULT_ACCESS_BASE,
    DEFAULT_CONFIG,
    SHUTDOWN_RETENTION_HOURS,
    expiry_text,
    fmt_ms,
    human_duration,
    jupyter_base,
    jupyter_url,
    mask_cookie,
    mask_token,
    normalize_cookie,
    pad,
    props,
    shutdown_retention_text,
    ssh_host,
)

ACTION_START_GPU = "start-with-gpu"
ACTION_START_CPU = "start-without-gpu"


# ------------------------------------------------------------------ auth ----
def cmd_auth(args):
    cfg = load_config(args.config)
    if args.auth_cmd == "status":
        client, _, source = build_client(args)
        print(f"source  : {source}")
        print(f"cookie  : {mask_cookie(client.cookie)}")
        if getattr(client, "token", None):
            data = client.openapi_request("GET", "/compute/instances")
            count = len(data) if isinstance(data, list) else 0
            print(f"token   : {mask_token(client.token)}")
            print(f"openapi : {client.access_base} (ok, {count} instances)")
        else:
            print("token   : (none)")
        if getattr(client, "cookie", None):
            me = client.request("GET", "/userinfo")
            print(f"user    : {me.get('username')} ({me.get('name')})")
            print(f"ns      : {me.get('namespace_path')}")
            print(f"base    : {client.base}")
        return
    if args.auth_cmd == "detect":
        client, _, source = build_client(args)
        parts = [mask_cookie(client.cookie)]
        if getattr(client, "token", None):
            parts.append("token:" + mask_token(client.token))
        print(f"{' '.join(parts)} ({source})")
        return
    if args.auth_cmd == "clear":
        clear_access = bool(getattr(args, "openapi", False))
        clear_all = bool(getattr(args, "all", False))
        removed = []
        if clear_all or not clear_access:
            if cfg.pop("cookie", None) is not None:
                removed.append("cookie")
        if clear_access or clear_all:
            if cfg.pop("access_token", None) is not None:
                removed.append("access token")
        save_config(cfg, args.config)
        if removed:
            print(f"removed stored {' and '.join(removed)} from {args.config}")
        else:
            print(f"no matching stored credentials in {args.config}")
        return
    if args.auth_cmd == "set":
        saved_access = None
        saved_cookie = None
        if getattr(args, "access_token", None):
            token = str(args.access_token).strip()
            if not token:
                fail("--access-token value is empty", 1)
            access_base = (
                getattr(args, "access_base", None)
                or cfg.get("access_base")
                or DEFAULT_ACCESS_BASE
            )
            probe = Client("", token=token, access_base=access_base)
            data = probe.openapi_request("GET", "/compute/instances")
            count = len(data) if isinstance(data, list) else 0
            cfg["access_token"] = token
            if getattr(args, "access_base", None):
                cfg["access_base"] = args.access_base.rstrip("/")
            saved_access = (token, access_base, count)
        if (args.from_firefox or getattr(args, "cookie_file", None)
                or getattr(args, "cookie", None)
                or getattr(args, "session_token", None)):
            if args.from_firefox:
                cookie, profile = firefox_cookie()
                source = f"firefox:{profile}"
                if not cookie:
                    fail("no moark.com session cookie found in Firefox", 2)
            elif getattr(args, "cookie_file", None):
                cookie = normalize_cookie("@" + args.cookie_file)
                source = "--cookie-file"
            elif getattr(args, "cookie", None):
                cookie = normalize_cookie(args.cookie)
                source = "--cookie"
            else:
                cookie = normalize_cookie(args.session_token)
                source = "--session-token"
            cfg["cookie"] = cookie
            if getattr(args, "namespace", None):
                cfg["namespace"] = args.namespace
            if getattr(args, "base", None):
                cfg["base"] = args.base.rstrip("/")
            me = Client(
                cookie, cfg.get("base") or "https://moark.com/api/base"
            ).request("GET", "/userinfo")
            cfg["namespace"] = me.get("namespace_path") or cfg.get("namespace")
            saved_cookie = (cookie, source, me)
        if not saved_access and not saved_cookie:
            fail("auth set needs --from-firefox, --cookie, --cookie-file, "
                 "--session-token or --access-token", 1)
        if getattr(args, "namespace", None):
            cfg["namespace"] = args.namespace
        if getattr(args, "base", None):
            cfg["base"] = args.base.rstrip("/")
        save_config(cfg, args.config)
        if saved_access:
            token, access_base, count = saved_access
            print(f"stored access token {mask_token(token)} -> {args.config}")
            print(f"openapi {access_base}: ok, {count} instance(s) visible")
        if saved_cookie:
            cookie, source, me = saved_cookie
            print(f"stored {mask_cookie(cookie)} from {source} -> {args.config}")
            print(f"user {me.get('username')}, namespace {cfg.get('namespace')}")
        return
    fail(f"unknown auth command {args.auth_cmd}", 1)


# --------------------------------------------------------------- aliases ----
def cmd_alias(args):
    cfg_path = getattr(args, "config", DEFAULT_CONFIG)
    cfg = load_config(cfg_path)
    aliases = aliases_of(cfg)
    sub = str(getattr(args, "alias_cmd", None) or "list")
    name = getattr(args, "alias_name", None)
    ref = getattr(args, "alias_ref", None)
    started = time.time()
    if sub in ("list", "ls") or not name:
        data = {
            "config": cfg_path,
            "aliases": {key: aliases[key] for key in sorted(aliases)},
        }
        if getattr(args, "json", False):
            jlab_ops.emit_envelope("alias list", data, started)
        else:
            if not aliases:
                print(f"no aliases configured in {cfg_path}")
            for key in sorted(aliases):
                print(f"{key:16} -> {aliases[key]}")
        return data
    if any(ch in str(name) for ch in " \r\n\t/") or not str(name):
        fail("alias name must be a non-empty token without spaces or '/'", 1)
    if sub in ("set", "add"):
        if not ref:
            fail("alias set needs <name> <selector>", 1)
        aliases[str(name)] = str(ref)
        cfg["aliases"] = aliases
        save_config(cfg, cfg_path)
        data = {"config": cfg_path, "name": str(name), "selector": str(ref)}
        if getattr(args, "json", False):
            jlab_ops.emit_envelope("alias set", data, started)
        else:
            print(f"{name} -> {ref} (saved to {cfg_path})")
        return data
    if sub in ("rm", "remove", "del", "delete"):
        if str(name) not in aliases:
            fail(f"no such alias: {name}", 1)
        previous = aliases.pop(str(name))
        cfg["aliases"] = aliases
        save_config(cfg, cfg_path)
        data = {"config": cfg_path, "name": str(name), "removed_selector": previous}
        if getattr(args, "json", False):
            jlab_ops.emit_envelope("alias rm", data, started)
        else:
            print(f"removed alias {name} (was {previous})")
        return data
    fail(f"unknown alias command: {sub}", 1)


def cmd_self_test(args):
    """Read-only preflight: config, credentials, namespace, instances, aliases."""
    started = time.time()
    cfg_path = getattr(args, "config", DEFAULT_CONFIG)
    cfg = load_config(cfg_path)
    aliases = aliases_of(cfg)
    checks = {}
    remediations = []
    source = "-"
    client = None
    instances = []
    namespace = ""
    try:
        client, cfg, source = build_client(args)
        checks["credentials"] = "ok"
    except MoarkError as exc:
        checks["credentials"] = "missing"
        remediations.append(str(exc))
    if client is not None:
        try:
            namespace = namespace_of(args, cfg, client)
            checks["namespace"] = "ok" if namespace else "default"
        except MoarkError as exc:
            checks["namespace"] = "failed"
            remediations.append(str(exc))
        try:
            instances = list_instances(client, namespace)
            checks["instances"] = "ok" if instances else "empty"
        except MoarkError as exc:
            checks["instances"] = "failed"
            remediations.append(str(exc))
    unresolved = []
    for alias, target in sorted(aliases.items()):
        match, _problem = resolve_instance_ref(instances, target)
        if match is None and instances:
            unresolved.append(alias)
    checks["aliases"] = "ok" if aliases and not unresolved else (
        "unresolved" if unresolved else "none"
    )
    if unresolved:
        remediations.append("aliases do not resolve: " + ", ".join(unresolved))
    deep = []
    if getattr(args, "deep", False) and client is not None:
        for inst in instances:
            if inst.get("status") != "running":
                continue
            ident = str(inst.get("ident") or inst.get("id"))
            try:
                inst, base, _token = prepare_jlab(args, client, ident)
                status = jlab.api("/api/status")
                deep.append({"instance": ident, "status": "ok",
                             "jupyter": base, "kernels": status.get("kernels")})
            except (MoarkError, SystemExit) as exc:
                deep.append({"instance": ident, "status": "failed", "detail": str(exc)})
        checks["deep_jupyter"] = "ok" if deep and all(
            item["status"] == "ok" for item in deep
        ) else ("none" if not deep else "failed")
    report = {
        "config": cfg_path,
        "source": source,
        "namespace": namespace,
        "instance_count": len(instances),
        "aliases": {key: aliases[key] for key in sorted(aliases)},
        "checks": checks,
        "deep": deep,
        "remediations": remediations,
    }
    failed = checks.get("credentials") != "ok" or any(
        value in ("failed", "unresolved") for value in checks.values()
    )
    if getattr(args, "json", False):
        error = jlab_ops.error_payload(
            "one or more preflight checks failed", "self_test_failed", True
        ) if failed else None
        jlab_ops.emit_envelope("self-test", report, started, error)
    else:
        print(f"config    : {cfg_path}")
        print(f"source    : {source}")
        print(f"namespace : {namespace or '-'}")
        print(f"instances : {len(instances)}")
        for key, value in checks.items():
            print(f"{key:12} {value}")
        for item in deep:
            print(f"  deep {item.get('instance')}: {item.get('status')}")
        for hint in remediations:
            print(f"hint: {hint}")
    if failed:
        raise MoarkError("preflight self-test failed", 2)
    return report


# ------------------------------------------------------------- instances ----
def render_table(instances, wide=False):
    if not instances:
        print("no instances")
        return
    columns = [
        ("IDENT", 16, False), ("ID", 6, True), ("STATUS", 10, False),
        ("GPU", 16, False), ("GPU#", 4, True), ("vCPU", 4, True),
        ("RAM", 6, True), ("DISK", 11, False), ("BILLING", 12, False),
        ("RUNTIME", 8, False), ("EXPIRES", 22, False),
    ]
    if wide:
        columns += [("VM_ID", 18, False), ("SSH", 21, False), ("MACHINE", 24, False)]
    print("  ".join(pad(name, width, right) for name, width, right in columns).rstrip())
    def sort_key(inst):
        raw = inst.get("id")
        try:
            return (1, -int(raw))
        except (TypeError, ValueError):
            return (0, str(raw or ""))
    for inst in sorted(instances, key=sort_key):
        status = inst.get("status", "?")
        if inst.get("machine_unavailable"):
            status += "!"
        row = [
            inst.get("ident", "-"), str(inst.get("id", "-")), status,
            inst.get("gpu_model", "-"), str(inst.get("gpu_num", 0)),
            str(inst.get("cpu_num", "-")), f"{inst.get('ram', '-')}G",
            f"{inst.get('system_disk', '-')}/{inst.get('data_disk', '-')}",
            (inst.get("billing_type") or "-").replace("_", "-"),
            human_duration(inst.get("runtime")), expiry_text(inst),
        ]
        if wide:
            meta = props(inst)
            host = ssh_host(inst)
            row += [
                meta.get("vm_id", "-"),
                f"{host}:{meta.get('ssh_port', '-')}" if host else "-",
                inst.get("machine_ident", "-"),
            ]
        cells = [pad(value, columns[i][1], columns[i][2]) for i, value in enumerate(row)]
        print("  ".join(cells).rstrip())


def cmd_instances(args):
    client, _, _ = build_client(args)
    ns = namespace_of(args, load_config(args.config), client)
    instances = list_instances(client, ns, creator=args.creator)
    if args.status:
        wanted = {s.strip() for s in args.status.split(",") if s.strip()}
        instances = [i for i in instances if i.get("status") in wanted]
    if args.json:
        print(json.dumps(instances, ensure_ascii=False, indent=2))
    else:
        render_table(instances, wide=args.wide)


def cmd_show(args):
    client, cfg, _ = build_client(args)
    ns = namespace_of(args, cfg, client)
    inst = pick_instance(client, ns, args.ident, cfg)
    if args.json:
        print(json.dumps(inst, ensure_ascii=False, indent=2))
        return
    meta = props(inst)
    jupyter_link = None
    if meta.get("jupyter_host") or ssh_host(inst):
        try:
            jupyter_link = jupyter_base(inst)
        except ValueError:
            jupyter_link = None
    rows = [
        ("ident", inst.get("ident")), ("id", inst.get("id")),
        ("status", inst.get("status")),
        ("gpu", f"{inst.get('gpu_model')} x{inst.get('gpu_num')} "
                f"(idle {inst.get('gpu_idle')})"),
        ("vram", f"{inst.get('vram')} GB"),
        ("cpu/ram", f"{inst.get('cpu_num')} vCPU / {inst.get('ram')} GB"),
        ("disk", f"system {inst.get('system_disk')} GB / data {inst.get('data_disk')} GB"),
        ("billing", inst.get("billing_type")),
        ("runtime", human_duration(inst.get("runtime"))),
        ("created", fmt_ms(inst.get("created_at"))),
        ("started", fmt_ms(inst.get("started_at"))),
        ("stopped", fmt_ms(inst.get("stopped_at"))),
        ("retained", shutdown_retention_text(inst)),
        ("expires", expiry_text(inst)), ("machine", inst.get("machine_ident")),
        ("image_id", inst.get("image_id")), ("product_id", inst.get("product_id")),
        ("vm_id", meta.get("vm_id")),
        ("ssh", f"{meta.get('ssh_user')}@{ssh_host(inst)} -p {meta.get('ssh_port')}"
                if meta.get("ssh_host") else None),
        ("jupyter", jupyter_link),
        ("run_mode", inst.get("run_mode")), ("enable_port", inst.get("enable_port")),
    ]
    for key, value in rows:
        print(f"{key:12} {value if value is not None else '-'}")
    if inst.get("status") == "running" and inst.get("enable_port"):
        try:
            ports = client.request("GET", f"/market/{ns}/instances/{instance_id(inst)}/ports") or []
            text = ", ".join(str(p.get("port", p)) for p in ports) or "none"
            print(f"{'ports':12} {text}")
        except MoarkError as exc:
            print(f"{'ports':12} ({exc})")


# --------------------------------------------------------------- actions ----
def _with_instance(args):
    client, cfg, _ = build_client(args)
    ns = namespace_of(args, cfg, client)
    return client, ns, cfg, pick_instance(client, ns, args.ident, cfg)


def _default_selector(args, cfg, instances):
    if getattr(args, "ident", None):
        return args.ident
    env = os.environ.get("MOARK_DEFAULT_INSTANCE") or os.environ.get("MOARK_DEFAULT_INSTANCE")
    if env:
        return env
    ref = cfg.get("default_instance") or cfg.get("default_inst")
    if ref:
        return ref
    if len(instances) == 1:
        return instances[0].get("ident")
    return None


def _lifecycle_targets(args, client, ns, cfg):
    instances = list_instances(client, ns)
    if getattr(args, "all", False):
        if getattr(args, "ident", None):
            fail("pass either <ident> or --all, not both", 1)
        if not instances:
            fail("no instances to operate on", 2)
        return instances, instances, "--all"
    ref = _default_selector(args, cfg, instances)
    if not ref:
        fail("instance selector required (pass <ident>, set default_instance, "
             "or use --all)", 1)
    selector = ref
    aliases = aliases_of(cfg)
    if selector in aliases:
        selector = aliases.get(selector)
    match, problem = resolve_instance_ref(instances, selector)
    if match is None:
        kind, message = problem or ("missing", f"instance not found: {ref}")
        if ref in aliases:
            message = f"alias '{ref}' -> '{aliases.get(ref)}': {message}"
        fail(message, 1)
    return [match], instances, ref


def _alias_names(inst, cfg, instances):
    names = []
    for name, target in aliases_of(cfg).items():
        match, _problem = resolve_instance_ref(instances, target)
        if match is not None and str(match.get("id")) == str(inst.get("id")):
            names.append(name)
    return names


def _current_status(client, ns, inst):
    try:
        items = list_instances(client, ns)
    except MoarkError:
        return None
    for item in items:
        if str(item.get("id")) == str(inst.get("id")):
            return item.get("status")
    return None


def _lifecycle(args, kind):
    client, cfg, _source = build_client(args)
    ns = namespace_of(args, cfg, client)
    targets, all_instances, selector_label = _lifecycle_targets(args, client, ns, cfg)
    json_mode = bool(getattr(args, "json", False))
    started = time.time()
    if kind == "start":
        use_cpu = bool(getattr(args, "no_gpu", False)
                       or getattr(args, "cpu_only", False)
                       or getattr(args, "run_mode", None) == "cpu")
        wanted = "running"
        verb = ACTION_START_CPU if use_cpu else ACTION_START_GPU
        command_name = "start"
    elif kind == "stop":
        use_cpu = False
        wanted = "stopped"
        verb = "shutdown"
        command_name = "stop"
    else:
        use_cpu = False
        wanted = "running"
        verb = "reboot"
        command_name = "reboot"
    receips = []
    errors = []
    for inst in targets:
        ident = inst.get("ident")
        before = inst.get("status")
        rec = {
            "selector": selector_label if selector_label != "--all" else "--all",
            "resolved_instance_id": str(inst.get("id") if inst.get("id") is not None else ident),
            "instance_ident": ident,
            "local_aliases": _alias_names(inst, cfg, all_instances),
            "before": before,
            "after": before,
            "desired": wanted,
            "request_sent": False,
            "request_accepted": None,
            "request_error": None,
            "waited": False,
            "wait_completed": False,
            "settled": False,
        }
        if kind == "start":
            rec["start_mode"] = "with_gpu" if not use_cpu else "with_out_gpu"
            rec["with_accelerator_requested"] = not use_cpu
        skip_request = False
        if kind == "start":
            if before == "running":
                skip_request = True
                rec["request_accepted"] = True
                rec["start_mode"] = "not_requested_already_running"
                rec["after"] = "running"
                rec["settled"] = True
                rec["wait_completed"] = bool(args.wait)
            elif before not in ("stopped", "failed"):
                skip_request = True
                message = f"{ident} is {before}; wait for it to settle"
                rec["request_error"] = message
                rec["request_accepted"] = False
                errors.append(message)
            elif (not use_cpu and inst.get("gpu_idle") is not None
                  and inst.get("machine_ident")):
                idle = int(inst.get("gpu_idle") or 0)
                need = int(inst.get("gpu_num") or 0)
                if idle < need and not args.force:
                    skip_request = True
                    message = (f"not enough idle GPUs on {inst.get('machine_ident')} "
                               f"({idle} idle < {need} needed). Use --no-gpu for a CPU "
                               "container or --force to try anyway.")
                    rec["request_error"] = message
                    rec["request_accepted"] = False
                    errors.append(message)
        elif kind == "stop":
            if before == "stopped":
                skip_request = True
                rec["request_accepted"] = True
                rec["after"] = "stopped"
                rec["settled"] = True
                rec["wait_completed"] = bool(args.wait)
            elif recently_started(inst) and not args.force:
                skip_request = True
                message = (f"{ident} was started less than 2 minutes ago; power "
                           "cycling this fast can trip moark risk control. Wait a "
                           "bit or pass --force.")
                rec["request_error"] = message
                rec["request_accepted"] = False
                errors.append(message)
        else:
            if before != "running":
                skip_request = True
                message = f"{ident} is {before}; start it first"
                rec["request_error"] = message
                rec["request_accepted"] = False
                errors.append(message)
        if not skip_request:
            try:
                action(client, ns, inst, verb, wait=False,
                       timeout=args.wait_timeout, quiet=True)
                rec["request_sent"] = True
                rec["request_accepted"] = True
            except MoarkError as exc:
                rec["request_sent"] = True
                rec["request_accepted"] = False
                rec["request_error"] = str(exc)
                errors.append(str(exc))
        if rec["request_accepted"] is True and not skip_request:
            if args.wait:
                rec["waited"] = True
                try:
                    if verb == "reboot":
                        time.sleep(3)
                    final = wait_status(
                        client, ns, inst.get("id"), {wanted},
                        args.wait_timeout, ident,
                    )
                    rec["after"] = final.get("status")
                    rec["wait_completed"] = True
                    rec["settled"] = rec["after"] == wanted
                except MoarkError as exc:
                    rec["request_error"] = str(exc)
                    rec["after"] = _current_status(client, ns, inst) or rec["after"]
                    errors.append(str(exc))
            else:
                rec["after"] = _current_status(client, ns, inst) or rec["after"]
                rec["settled"] = rec["after"] == wanted
        elif rec["request_accepted"] is True and skip_request:
            rec["wait_completed"] = bool(args.wait)
            rec["settled"] = True
        if rec["after"] == "running" and kind in ("start", "reboot") and rec["settled"]:
            selector = rec["local_aliases"][0] if rec["local_aliases"] else ident
            rec["next_step"] = f"moark jlab {selector} doctor --json"
        elif kind == "stop" and rec["settled"]:
            selector = rec["local_aliases"][0] if rec["local_aliases"] else ident
            rec["next_step"] = f"moark start {selector} --wait"
        receips.append(rec)
        if not json_mode:
            state = "->" if rec["request_sent"] else "=="
            print(f"{ident}: {before} {state} {rec['after']} "
                  f"(settled={rec['settled']})")
            if (kind == "stop" and rec["settled"] and rec["request_sent"]):
                print(f"{ident}: disks kept ~{SHUTDOWN_RETENTION_HOURS}h "
                      f"(关机保留磁盘，非删除); resume with `moark start {ident}`")
            if rec["request_error"]:
                print(f"{ident}: error: {rec['request_error']}", file=sys.stderr)
    data = {
        "receipts": receips,
        "count": len(receips),
        "settled_count": len([item for item in receips if item.get("settled")]),
    }
    if json_mode:
        error = None
        if errors:
            error = jlab_ops.error_payload("; ".join(errors),
                                           "lifecycle_error", True)
        payload = jlab_ops.envelope(command_name, data, started, error)
        payload["receipts"] = receips
        payload["target"] = selector_label
        payload["count"] = len(receips)
        payload["settled_count"] = data["settled_count"]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if errors:
        raise MoarkError(errors[0], 2)


def cmd_start(args):
    _lifecycle(args, "start")


def recently_started(inst, seconds=120):
    """True if the instance was powered on within the last `seconds`."""
    started = inst.get("started_at")
    try:
        return bool(started) and time.time() * 1000 - float(started) < seconds * 1000
    except (TypeError, ValueError):
        return False


def cmd_stop(args):
    _lifecycle(args, "stop")


def cmd_reboot(args):
    _lifecycle(args, "reboot")


def cmd_rm(args):
    client, ns, cfg, inst = _with_instance(args)
    if not getattr(client, "cookie", None):
        fail("destroying an instance needs a dashboard session cookie; "
             "official OpenAPI v1 has no destroy endpoint", 2)
    ident = inst.get("ident")
    if not args.yes:
        if not sys.stdin.isatty():
            fail("refusing to destroy without --yes (stdin is not a TTY); "
                 f"use `moark stop {ident}` to shut down and keep disks for "
                 f"~{SHUTDOWN_RETENTION_HOURS}h, or pass --yes to destroy "
                 "permanently", 1)
        print(f"Destroy {inst.get('ident')} (id {inst.get('id')}, "
              f"{inst.get('gpu_model')} x{inst.get('gpu_num')})? "
              "Disks and notebooks on /data are lost permanently. "
              f"To shut down and keep disks instead, use: moark stop {ident}")
        if input(f"Type {inst.get('ident')} to confirm: ").strip() != inst.get("ident"):
            fail("confirmation did not match; aborted", 1)
    client.request("DELETE", f"/market/{ns}/instances/{instance_id(inst)}")
    print(f"{inst.get('ident')}: destroy requested (disks wiped)")


def cmd_ports(args):
    client, ns, cfg, inst = _with_instance(args)
    base = f"/market/{ns}/instances/{instance_id(inst)}"
    if args.ports_cmd == "list":
        ports = client.request("GET", base + "/ports") or []
        if args.json:
            print(json.dumps(ports, ensure_ascii=False, indent=2))
        elif not ports:
            print("no published ports")
        else:
            for item in ports:
                if isinstance(item, dict):
                    print(f"{item.get('port')}  {item.get('protocol', 'HTTP')}")
                else:
                    print(item)
        return
    if not args.ports:
        fail(f"ports {args.ports_cmd} needs port number(s)", 1)
    if args.ports_cmd == "add":
        numbers = []
        for raw in args.ports:
            try:
                port = int(raw)
            except ValueError:
                fail(f"invalid port: {raw}", 1)
            if not 1024 < port <= 29999:
                fail(f"port out of range 1025-29999: {port}", 1)
            numbers.append(port)
        body = [{"port": p, "protocol": args.protocol.upper()} for p in numbers]
        client.request("POST", base + "/ports", body=body)
        print(f"{inst.get('ident')}: published {', '.join(map(str, numbers))}")
        return
    for raw in args.ports:
        client.request("DELETE", base + "/ports", query={"port": raw})
        print(f"{inst.get('ident')}: removed port {raw}")


def cmd_claw(args):
    client, _, _ = build_client(args)
    ns = namespace_of(args, load_config(args.config), client)
    data = client.request("GET", f"/market/{ns}/instances/claw-url")
    print(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2))


# -------------------------------------------------------------- jupyter ----
def cmd_jupyter(args):
    client, cfg, _ = build_client(args)
    ns = namespace_of(args, cfg, client)
    inst = pick_instance(client, ns, args.ident, cfg)
    if args.url_only:
        print(jupyter_url(inst, ""))
        return
    if inst.get("status") != "running":
        fail(f"{inst.get('ident')} is {inst.get('status')}; start it first", 2)
    token = jupyter_token(client, ns, inst)
    if args.token_only:
        print(token)
    elif args.json:
        print(json.dumps({"url": jupyter_url(inst, token), "base": jupyter_base(inst),
                          "token": token, "vm_id": props(inst).get("vm_id")},
                         ensure_ascii=False, indent=2))
    else:
        print(jupyter_url(inst, token))


def cmd_ssh(args):
    client, ns, cfg, inst = _with_instance(args)
    argv = ssh_argv(inst)
    for spec in args.forward:
        argv += ["-L", spec]
    if args.tunnel or (args.forward and not (args.shell or args.remote_cmd)):
        raise SystemExit(subprocess.call(argv + ["-CNg"]))
    if args.shell:
        raise SystemExit(subprocess.call(argv + ["-t"]))
    if not args.remote_cmd:
        print(" ".join(argv))
        return
    raise SystemExit(subprocess.call(argv + [" ".join(args.remote_cmd)]))


def cmd_run_or_exec(args, mode):
    client, _, _ = build_client(args)
    prepare_jlab(args, client, args.ident)
    as_json = bool(getattr(args, "json", False))
    started = time.time()
    if mode == "sh":
        report = jlab_ops.shell_report(args.code)
        if as_json:
            error = None
            if report.get("exit_code"):
                error = jlab_ops.error_payload(
                    f"remote command exited {report.get('exit_code')}",
                    "remote_exit_error",
                )
            jlab_ops.emit_envelope("exec", report, started, error)
        else:
            if report.get("stdout"):
                sys.stdout.write(str(report.get("stdout")))
            if report.get("stderr"):
                sys.stderr.write(str(report.get("stderr")))
        if report.get("exit_code"):
            raise MoarkError(
                f"remote command exited {report.get('exit_code')}", 3
            )
        return
    outputs, failed = jlab.execute(args.code, quiet=as_json)
    streams = [{"stream": k, "text": v} for k, v in outputs]
    if as_json:
        error = jlab_ops.error_payload(
            "remote execution raised an error", "remote_execution_error"
        ) if failed else None
        jlab_ops.emit_envelope("py", {"streams": streams}, started, error)
    if failed:
        raise MoarkError("remote execution raised an error", 3)


def cmd_jlab(args):
    client, _, _ = build_client(args)
    inst, base, token = prepare_jlab(args, client, args.ident)
    verb = str(args.jlab_cmd)
    rest = list(getattr(args, "rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    if "--json" in rest:
        as_json = True
        rest = [item for item in rest if item != "--json"]
    if verb in ("terms", "terminals"):
        verb = "term"
    if verb in ("jobs",):
        verb = "job"
    started = time.time()
    if verb == "doctor":
        report = jlab_ops.doctor_report()
        report.update({
            "instance": inst.get("ident"),
            "instance_status": inst.get("status"),
            "jupyter": base,
            "token_set": bool(token),
            "token_chars": len(token or ""),
        })
        if as_json:
            jlab_ops.emit_envelope("jlab doctor", report, started)
        else:
            print(f"instance : {inst.get('ident')} ({inst.get('status')})")
            print(f"jupyter  : {base}")
            print(f"token    : {'set (' + str(len(token)) + ' chars)' if token else 'MISSING'}")
            status = jlab.api("/api/status")
            specs = jlab.api("/api/kernelspecs")
            print(f"server   : ok (started {status.get('started')})")
            print(f"kernels  : {status.get('kernels')} running")
            print("specs    : " + ", ".join(specs.get("kernelspecs", {})))
            for key, value in report.get("checks", {}).items():
                print(f"{key:18} {value}")
            for hint in report.get("remediations", []):
                print(f"hint: {hint}")
        return
    if verb in ("self-test", "self_test", "check"):
        report = jlab_ops.doctor_report()
        report["instance"] = inst.get("ident")
        report["jupyter"] = base
        if as_json:
            error = None
            if any(value not in ("ok", "no_kernelspecs") for value in report.get("checks", {}).values()):
                error = jlab_ops.error_payload(
                    "one or more Jupyter capabilities are missing or failed",
                    "self_test_failed", True,
                )
            jlab_ops.emit_envelope("jlab self-test", report, started, error)
        else:
            for key, value in report.get("checks", {}).items():
                print(f"{key:18} {value}")
            for hint in report.get("remediations", []):
                print(f"hint: {hint}")
        if any(value not in ("ok", "no_kernelspecs") for value in report.get("checks", {}).values()):
            raise MoarkError("Jupyter self-test found a missing or failed capability", 2)
        return
    if verb == "status":
        jlab.cmd_status(as_json)
        return
    if verb == "ls":
        jlab.cmd_ls(rest[0] if rest else "", as_json)
        return
    if verb == "kernels":
        jlab.cmd_kernels(as_json)
        return
    if verb == "clean":
        jlab.cmd_clean(as_json)
        return
    if verb == "stat":
        flags, positions = jlab_ops.parse_rest_flags(
            rest, value_flags=("--timeout",), bool_flags=()
        )
        if len(positions) != 1:
            fail("jlab stat needs <remote-path>", 1)
        jlab_ops.cmd_stat(
            positions[0], as_json=as_json,
            timeout=int(flags.get("--timeout", 0)) or None,
        )
        return
    if verb == "mkdir":
        flags, positions = jlab_ops.parse_rest_flags(
            rest, value_flags=("--timeout",), bool_flags=()
        )
        if len(positions) != 1:
            fail("jlab mkdir needs <remote-dir>", 1)
        jlab_ops.cmd_mkdir(
            positions[0], as_json=as_json,
            timeout=int(flags.get("--timeout", 0)) or None,
        )
        return
    if verb == "put":
        flags, positions = jlab_ops.parse_rest_flags(
            rest, value_flags=("--timeout",),
            bool_flags=("--overwrite",),
        )
        if len(positions) != 2:
            fail("jlab put needs <local> <remote>", 1)
        jlab_ops.cmd_put(
            positions[0], positions[1], as_json=as_json,
            overwrite=bool(flags.get("--overwrite")),
            timeout=int(flags.get("--timeout", 0)) or None,
        )
        return
    if verb == "get":
        flags, positions = jlab_ops.parse_rest_flags(
            rest, value_flags=("--timeout",),
            bool_flags=("--overwrite",),
        )
        if len(positions) != 2:
            fail("jlab get needs <remote> <local>", 1)
        jlab_ops.cmd_get(
            positions[0], positions[1], as_json=as_json,
            overwrite=bool(flags.get("--overwrite")),
            timeout=int(flags.get("--timeout", 0)) or None,
        )
        return
    if verb == "term":
        jlab_ops.cmd_terminal(rest, as_json=as_json)
        return
    if verb == "job":
        jlab_ops.cmd_job(rest, as_json=as_json)
        return
    if verb in ("run", "sh"):
        if not rest:
            fail(f"jlab {verb} needs code or a command", 1)
        args.code = " ".join(rest)
        args.json = as_json
        cmd_run_or_exec(args, verb)
        return
    fail(f"unknown jlab command: {verb}", 1)


def cmd_doctor(args):
    client, cfg, source = build_client(args)
    ns = namespace_of(args, cfg, client)
    me = None
    if getattr(client, "cookie", None):
        me = client.request("GET", "/userinfo")
    instances = list_instances(client, ns)
    counts = {}
    for inst in instances:
        counts[inst.get("status")] = counts.get(inst.get("status"), 0) + 1
    print(f"auth     : {source}")
    print(f"cookie   : {mask_cookie(client.cookie)}")
    if getattr(client, "token", None):
        print(f"token    : {mask_token(client.token)}")
        print(f"access   : {client.access_base}")
    else:
        print("token    : (none)")
    print(f"base     : {client.base}")
    if me:
        print(f"user     : {me.get('username')} ({me.get('name')})")
    print(f"ns       : {ns or '-'}")
    print(f"instances: {len(instances)}")
    print("statuses : " + (", ".join(f"{k}={v}" for k, v in counts.items()) or "-"))
    if not args.ident:
        return
    inst = pick_instance(client, ns, args.ident, cfg)
    print(f"instance : {inst.get('ident')} {inst.get('status')} "
          f"{inst.get('gpu_model')} x{inst.get('gpu_num')}")
    print(f"jupyter  : {jupyter_base(inst)}")
    if inst.get("status") != "running":
        print("jupyter  : skipped (instance not running)")
        return
    try:
        prepare_jlab(args, client, args.ident)
        status = jlab.api("/api/status")
        print(f"jupyter ok: started {status.get('started')}, "
              f"kernels {status.get('kernels')}")
    except MoarkError as exc:
        print(f"jupyter  : {exc}")
