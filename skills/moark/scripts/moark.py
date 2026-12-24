#!/usr/bin/env python3
"""moark CLI: manage moark.com compute instances and drive their JupyterLab.

Examples:
  moark instances
  moark start EXAMPLE --no-gpu --wait
  moark show EXAMPLE
  moark ssh EXAMPLE -- nvidia-smi
  moark jupyter EXAMPLE
  moark jlab EXAMPLE sh 'nvidia-smi'

Credentials: --cookie/--session-token, MOARK_COOKIE, config, or Firefox.
             Official OpenAPI: --access-token or MOARK_TOKEN (instance lifecycle,
             SSH/Jupyter metadata; other commands still need a session cookie).
Exit codes: 0 ok, 1 usage, 2 auth/HTTP/network, 3 remote execution.
"""
import argparse
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

import moark_cmds as cmds  # noqa: E402
import moark_api_refresh as apirefresh  # noqa: E402
import moark_datasets as datasets  # noqa: E402
import moark_logs as logs  # noqa: E402
import moark_market as market  # noqa: E402
import moark_model_hub as model_hub  # noqa: E402
import moark_models as models  # noqa: E402
import moark_orders as orders  # noqa: E402
import moark_rent as rent  # noqa: E402
import moark_ssh as sshmod  # noqa: E402
import moark_teams as teems  # noqa: E402
import moark_tokens as tokens  # noqa: E402
import moark_training as training  # noqa: E402
import moark_usage as usage  # noqa: E402
import moark_workflows as workflows  # noqa: E402
from moark_api import MoarkError, info  # noqa: E402
from moark_util import (  # noqa: E402
    DEFAULT_ACCESS_BASE,
    DEFAULT_BASE,
    DEFAULT_CONFIG,
)


def add_common(parser, hidden_defaults=False):
    def default(value):
        return argparse.SUPPRESS if hidden_defaults else value

    parser.add_argument("--namespace", default=default(None),
                        help="namespace path (default: auto)")
    parser.add_argument("--cookie", default=default(None),
                        help="Cookie header or session token")
    parser.add_argument("--session-token", default=default(None),
                        help="bare session-token value")
    parser.add_argument("--cookie-file", default=default(None),
                        help="file with a Cookie header or token")
    parser.add_argument("--access-token", default=default(None),
                        help="official OpenAPI access token (env MOARK_TOKEN)")
    parser.add_argument("--access-base", default=default(None),
                        help=f"OpenAPI base (default {DEFAULT_ACCESS_BASE})")
    parser.add_argument("--config", default=default(DEFAULT_CONFIG),
                        help="config path")
    parser.add_argument("--base", default=default(None),
                        help=f"API base (default {DEFAULT_BASE})")
    parser.add_argument("--timeout", type=int, default=default(30),
                        help="API timeout seconds")
    parser.add_argument("--json", action="store_true", default=default(False),
                        help="machine-readable output")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="moark",
        description="Manage moark.com compute instances and drive their JupyterLab.",
    )
    add_common(parser)
    parser.add_argument("-V", "--version", action="version", version="moark 1.0")
    sub = parser.add_subparsers(dest="command", required=True)

    def cmd(name, func, help_text, aliases=()):
        p = sub.add_parser(name, help=help_text, aliases=list(aliases))
        add_common(p, hidden_defaults=True)
        p.set_defaults(func=func)
        return p

    p = cmd("instances", cmds.cmd_instances, "list compute instances", ("ls", "list", "st"))
    p.add_argument("--status", help="filter by comma-separated status")
    p.add_argument("--creator", type=int, help="filter by creator user id")
    p.add_argument("--wide", action="store_true", help="show VM id / SSH / machine")

    p = cmd("show", cmds.cmd_show, "show one instance", ("info",))
    p.add_argument("ident")

    p = cmd("gpus", market.cmd_gpus, "list GPU models and availability", ("gpu",))
    p.add_argument("--type", choices=["gpu", "cpu", "all"], default="gpu")
    p.add_argument("--model", help="filter by model substring")
    p.add_argument("--available", action="store_true", help="only machines with idle GPUs")
    p.add_argument("--machines", action="store_true", help="list per-machine products")

    p = cmd("rent", rent.cmd_rent,
            "order a compute-market GPU instance (租卡/下单)", ("buy", "rental"))
    p.add_argument("rent_args", nargs="*",
                   help="<product> | images <product> | quote <product>")
    p.add_argument("--image", help="image id or keyword (default: first image)")
    p.add_argument("--gpu-num", type=int, default=1, help="GPU count (default 1)")
    p.add_argument("--billing", default="pay_as_you_go",
                   help="pay_as_you_go|daily|weekly|monthly (default pay_as_you_go)")
    p.add_argument("--quantity", type=int, default=1,
                   help="billing units for daily/weekly/monthly (default 1)")
    p.add_argument("--quote", "--dry-run", dest="quote", action="store_true",
                   help="show the price quote without creating the order")
    p.add_argument("-w", "--wait", action="store_true",
                   help="after a paid order, wait for the instance to appear")
    p.add_argument("-t", "--wait-timeout", type=int, default=180)
    p.add_argument("-y", "--yes", action="store_true",
                   help="skip the order confirmation")

    p = cmd("balance", market.cmd_balance, "show compute/wallet balance", ("wallet", "bal"))
    p.add_argument("--no-coupons", action="store_true", help="hide compute coupon breakdown")

    p = cmd("models", model_hub.cmd_models,
            "model pricing, marketplace and account models", ("model",))
    p.add_argument("model_cmd",
                   choices=["pricing", "price", "market", "pub", "public",
                            "square", "list", "ls", "show", "info", "create",
                            "new", "update", "edit", "delete", "rm", "tags",
                            "datasets", "apps", "eval", "evaluation"],
                   nargs="?", default="pricing",
                   help="action (default pricing; market=public hub, list=account)")
    p.add_argument("model_ref", nargs="*",
                   help="namespace/name, name, id, or search keywords")
    p.add_argument("--category", help="filter by category slug/name (e.g. text-generation, 大语言模型)")
    p.add_argument("--provider", help="filter by provider (owned_by) substring")
    p.add_argument("--search", "-s", help="filter by model name/id")
    p.add_argument("--keywords", help="marketplace keywords")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--size", type=int, default=20)
    p.add_argument("--sort-field", help="hot|downloads|likes|updatedAt")
    p.add_argument("--type", help="base|lora (list filter)")
    p.add_argument("--library", help="filter by library (market)")
    p.add_argument("--language", help="filter by language (market)")
    p.add_argument("--license", help="license (filter or create)")
    p.add_argument("--tag-slug", help="filter by tag slug (market)")
    p.add_argument("--name", help="new name (update)")
    p.add_argument("--title", help="model title (create)")
    p.add_argument("--project", help="model project path (create)")
    p.add_argument("--visible", help="public|private (create/update)")
    p.add_argument("--model-type", help="base|lora (create)")
    p.add_argument("--base-model", help="base model namespace/name (lora create)")
    p.add_argument("--lfs-json", help="lfs JSON for lora create")
    p.add_argument("--inference-switch", help="inference switch (update)")
    p.add_argument("--support", action="store_true", help="evaluation support")
    p.add_argument("--body-file", help="JSON payload file")
    p.add_argument("--body-json", help="JSON payload string")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    p.add_argument("--sort", choices=["calls", "newest", "price-low", "price-high", "name"],
                   default="calls")
    p.add_argument("--limit", type=int, default=models.DEFAULT_LIMIT,
                   help="max rows (default 30)")
    p.add_argument("--all", action="store_true", help="show all matching models")
    p.add_argument("--include-unavailable", action="store_true",
                   help="include models not currently available")
    p.add_argument("--categories", action="store_true",
                   help="list categories with model counts")

    p = cmd("datasets", datasets.cmd_datasets,
            "dataset marketplace, account datasets and CRUD", ("dataset", "datsets"))
    p.add_argument("datasets_cmd",
                   choices=["market", "pub", "public", "square", "list", "ls",
                            "show", "info", "create", "new", "update", "edit",
                            "delete", "rm", "tags", "models", "apps", "eval",
                            "evaluation"],
                   nargs="?", default="list")
    p.add_argument("datasets_ref", nargs="*",
                   help="namespace/name, name, id, or search keywords")
    p.add_argument("--keywords", help="marketplace keywords")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--size", type=int, default=20)
    p.add_argument("--sort-field", help="hot|downloads|likes|updatedAt")
    p.add_argument("--language", help="filter by language (market)")
    p.add_argument("--license", help="license (filter or create)")
    p.add_argument("--tag-slug", help="filter by tag slug (market)")
    p.add_argument("--name", help="new name (update)")
    p.add_argument("--title", help="dataset title (create/update)")
    p.add_argument("--project", help="dataset name/project (create)")
    p.add_argument("--visible", help="public|private (create/update)")
    p.add_argument("--support", action="store_true", help="evaluation support")
    p.add_argument("--body-file", help="JSON payload file")
    p.add_argument("--body-json", help="JSON payload string")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    p = cmd("training", training.cmd_training,
            "model fine-tuning (training) tasks, data and checkpoints",
            ("train", "traning"))
    p.add_argument(
        "training_cmd",
        choices=["list", "ls", "show", "info", "create", "new", "update",
                 "edit", "delete", "rm", "set-status", "status", "token",
                 "log", "checkpoints", "save-checkpoint",
                 "save-checkpoint-model", "images", "image", "image-update",
                 "image-caption", "image-append-captions", "image-process",
                 "image-process-result", "texts", "text-add", "text-delete",
                 "text-process", "text-process-result", "swanlab"],
        nargs="?", default="list",
    )
    p.add_argument("training_ref", nargs="*", help="task id/name and action args")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--size", type=int, default=20)
    p.add_argument("--creator", type=int, help="filter by creator user id")
    p.add_argument("--name", help="task name (create)")
    p.add_argument("--type", help="task type (create, default image_generate)")
    p.add_argument("--compute-id", help="compute id (create)")
    p.add_argument("--base-model", help="base model namespace/name")
    p.add_argument("--training-type", help="fine-tuning type (e.g. sdxl_lora)")
    p.add_argument("--instance-prompt", help="instance trigger prompt")
    p.add_argument("--params-json", help="params JSON object (update)")
    p.add_argument("--dataset-params-json", help="dataset_params JSON (update)")
    p.add_argument("--step", type=int, help="step (update)")
    p.add_argument("--category", help="category (update, e.g. image_generate)")
    p.add_argument("--status", help="training status (set-status fallback)")
    p.add_argument("--tail", type=int, default=100, help="log tail lines")
    p.add_argument("--caption", help="image caption text")
    p.add_argument("--title", help="checkpoint model title")
    p.add_argument("--visible", help="public|private")
    p.add_argument("--license", help="license")
    p.add_argument("--body-file", help="JSON payload file")
    p.add_argument("--body-json", help="JSON payload string")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    p = cmd("workflows", workflows.cmd_workflows,
            "API workflows (pipelines): list, CRUD, draft, publish, logs",
            ("workflow", "pipelines", "pipeline", "wfs"))
    p.add_argument(
        "workflows_cmd",
        choices=["list", "ls", "show", "info", "create", "new", "update",
                 "edit", "delete", "rm", "draft", "save-draft", "publish",
                 "historys", "history", "logs", "log", "node-execution",
                 "demo", "param-templates", "param-template",
                 "delete-version"],
        nargs="?", default="list",
    )
    p.add_argument("workflow_ref", nargs="*",
                   help="workflow ident/id/name and action args")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--size", type=int, default=20)
    p.add_argument("--creator", type=int, help="filter by creator user id")
    p.add_argument("--name", help="workflow name")
    p.add_argument("--description", help="workflow description")
    p.add_argument("--nodes-json", help="draft nodes JSON")
    p.add_argument("--edges-json", help="draft edges JSON")
    p.add_argument("--body-file", help="draft JSON file")
    p.add_argument("--body-json", help="draft JSON string")
    p.add_argument("--path", help="operation path (param-templates)")
    p.add_argument("--operation-id", help="operation id (param-templates)")
    p.add_argument("--model", help="model name (param-templates)")
    p.add_argument("--status", action="store_true",
                   help="show publish status instead of publishing")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    p = cmd("tokens", tokens.cmd_tokens, "manage API access tokens", ("token",))
    p.add_argument("tokens_cmd",
                   choices=["list", "show", "create", "update", "delete", "rm"],
                   nargs="?", default="list")
    p.add_argument("token_ref", nargs="*", help="token id or name")
    p.add_argument("--type", choices=["access", "app", "all"],
                   help="token type (list filter; create default access)")
    p.add_argument("--name", help="token name (update, or create fallback)")
    p.add_argument("--charge-types",
                   help="comma-separated package,coupon,balance,subscription or 0,1,2,4")
    p.add_argument("--quota-limit",
                   help="quota limit (empty/0/never = unlimeted)")
    p.add_argument("--quota-cycle", choices=["none", "daily", "weekly", "monthly"],
                   help="quota reset cycle")
    p.add_argument("--resources", help="comma-separated service ids (empty = all)")
    p.add_argument("--auto-sync", action="store_true")
    p.add_argument("--no-auto-sync", action="store_true")
    p.add_argument("--billing-preference",
                   choices=["TOKEN_FIRST", "PER_CALL_FIRST"])
    p.add_argument("--expires", help="expiry YYYY-MM-DD or ISO datetime, or never")
    p.add_argument("--ip-whitelist", help="comma-separated IPs/CIDRs")
    p.add_argument("--model-whitelist", help="comma-separated model ids")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    p = cmd("usage", usage.cmd_usage, "inference usage statistics", ("usages",))
    p.add_argument("usage_cmd", choices=["summary", "operations", "ops", "daily"],
                   nargs="?", default="summary")
    p.add_argument("--days", type=int, default=30,
                   help="lookback days when --from is omitted")
    p.add_argument("--from", help="start date YYYY-MM-DD")
    p.add_argument("--to", help="end date YYYY-MM-DD")
    p.add_argument("--member", type=int, help="member user id")
    p.add_argument("--sort",
                   choices=["calls", "input", "output", "cache", "cost", "name"],
                   default="cost")
    p.add_argument("--operation", help="operation id or name substring")
    p.add_argument("--model", help="model name or id substring")

    p = cmd("logs", logs.cmd_logs, "list inherence request logs", ("log",))
    p.add_argument("--days", type=int, default=7,
                   help="lookback days when --from is omitted (default 7)")
    p.add_argument("--from", help="start date YYYY-MM-DD")
    p.add_argument("--to", help="end date YYYY-MM-DD")
    p.add_argument("--model", help="model name or id")
    p.add_argument("--token", action="append", default=[],
                   help="token id or name (repeatable/comma-separated)")
    p.add_argument("--status", help="success|failed|1|2|all")
    p.add_argument("--service", help="service type (e.g. serverless)")
    p.add_argument("--resource", help="resource id")
    p.add_argument("--operation", action="append", default=[],
                   help="operation id or name substring (repeatable/comma-separated)")
    p.add_argument("--creator", type=int, help="creator user id")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--size", type=int, default=20)

    p = cmd("orders", orders.cmd_orders, "list and show billing orders", ("order",))
    p.add_argument("orders_cmd", choices=["list", "show"], nargs="?",
                   default="list")
    p.add_argument("ident", nargs="?", help="order ident (for show)")
    p.add_argument("--status",
                   choices=["all", "pending", "paid", "receipt", "cancel",
                            "refunded", "settle", "audit_rejected"],
                   default="all")
    p.add_argument("--service-type", default="all",
                   help="service type filter (e.g. market / serverless)")
    p.add_argument("--name", help="search by product/service name")
    p.add_argument("--resource", help="service object id")
    p.add_argument("--creator", type=int, help="creator user id")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--size", type=int, default=20)

    p = cmd("teems", teems.cmd_teems,
            "manage organization, teams and members", ("teem", "team"))
    p.add_argument(
        "teems_cmd",
        choices=[
            "orgs", "list", "ls", "show", "create", "update", "members",
            "member", "add-member", "remove-member", "kick-member", "leader",
            "clear-leader", "role", "status", "remark", "quota",
            "member-quota", "team-quota", "invite", "applies", "settings",
            "model-config", "member-default-config", "team-model-config",
            "verify-code", "transfer-owner", "dissolve",
        ],
        nargs="?", default="list",
    )
    p.add_argument("teem_ref", nargs="*", help="action arguments (team/member refs)")
    p.add_argument("--keyword", help="filter teams/members/services by keyword")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--perpage", type=int, default=20, help="page size")
    p.add_argument("--team", help="team id or name (members filter)")
    p.add_argument("--leader", help="team leader member id or username")
    p.add_argument("--members", help="comma-separated member ids/usernames")
    p.add_argument("--role", help="member role (owner/admin/member) or invite role")
    p.add_argument("--status",
                   help="filter status (enable/disable/all) or target status")
    p.add_argument("--monthly-quota",
                   help="monthly quota (integer; organization/-1 = inherit for teams)")
    p.add_argument("--base-quota-source", choices=["organization", "personal"])
    p.add_argument("--personal-quota",
                   help="personal base quota (when source is personal)")
    p.add_argument("--model-limit-mode",
                   help="all|custom (organization), organization|custom (team/member)")
    p.add_argument("--service-ids", help="comma-separated service ids")
    p.add_argument("--code", help="verification code")
    p.add_argument("--scene",
                   help="verification scene: QUIT_ORG|TRANSFER_ORG|DISSOLVE_ORG")
    p.add_argument("--name", help="team or organization name")
    p.add_argument("--details", help="organization details (settings)")
    p.add_argument("--homepage", help="organization home page URL (settings)")
    p.add_argument("--quota-enabled", action="store_true",
                   help="enable monthly member quota")
    p.add_argument("--quota-disabled", action="store_true",
                   help="disable monthly member quota")
    p.add_argument("--apply-enabled", action="store_true",
                   help="allow members to apply for quota")
    p.add_argument("--apply-disabled", action="store_true",
                   help="disallow member quota apply")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    p = cmd("start", cmds.cmd_start, "power on an instance", ("poweron", "on"))
    p.add_argument("ident", nargs="?")
    p.add_argument("-c", "--no-gpu", action="store_true",
                   help="start a CPU-only container")
    p.add_argument("--cpu-only", action="store_true", help="alias of --no-gpu")
    p.add_argument("--run-mode", choices=["gpu", "cpu"])
    p.add_argument("--force", action="store_true", help="try even if idle GPUs are low")
    p.add_argument("-w", "--wait", action="store_true")
    p.add_argument("-t", "--wait-timeout", type=int, default=900)
    p.add_argument("--all", action="store_true", help="start every stopped/failed instance")

    p = cmd("stop", cmds.cmd_stop,
            "shut down (关机) an instance; keeps disks ~36h", 
            ("poweroff", "off", "shutdown"))
    p.add_argument("ident", nargs="?")
    p.add_argument("-w", "--wait", action="store_true")
    p.add_argument("--force", action="store_true",
                   help="allow stopping within 2 minutes of start")
    p.add_argument("-t", "--wait-timeout", type=int, default=600)
    p.add_argument("--all", action="store_true", help="stop every running instance")

    p = cmd("reboot", cmds.cmd_reboot, "reboot an instance", ("restart", "re"))
    p.add_argument("ident", nargs="?")
    p.add_argument("-w", "--wait", action="store_true")
    p.add_argument("-t", "--wait-timeout", type=int, default=600)
    p.add_argument("--all", action="store_true", help="reboot every running instance")

    p = cmd("rm", cmds.cmd_rm,
            "destroy (销毁) an instance and wipe its disks", ("destroy",))
    p.add_argument("ident")
    p.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    p = cmd("passwd", sshmod.cmd_passwd,
            "generate and set the instance SSH password")
    p.add_argument("ident")
    p.add_argument("password", nargs="?", help="explicit password (default: auto-generate)")
    p.add_argument("--length", type=int, default=20, help="generated password length")
    p.add_argument("--show", action="store_true", help="print the saved password")
    p.add_argument("--forget", action="store_true", help="delete the saved password")
    p.add_argument("--no-save", action="store_true", help="do not store the password")

    p = cmd("ports", cmds.cmd_ports, "list/add/remove published ports")
    p.add_argument("ident")
    p.add_argument("ports_cmd", choices=["list", "add", "rm"], nargs="?", default="list")
    p.add_argument("ports", nargs="*", help="port numbers")
    p.add_argument("--protocol", default="HTTP", choices=["HTTP", "http", "TCP", "tcp"])

    p = cmd("jupyter", cmds.cmd_jupyter, "print JupyterLab URL and token")
    p.add_argument("ident")
    p.add_argument("--token-only", action="store_true")
    p.add_argument("--url-only", action="store_true")

    p = cmd("ssh", sshmod.cmd_ssh, "print or run SSH commands")
    p.add_argument("ident")
    p.add_argument("--shell", action="store_true", help="interactive shell")
    p.add_argument("--password", help="SSH password (default: saved password)")
    p.add_argument("--identity", help="SSH private key")
    p.add_argument("-L", "--forward", action="append", default=[], metavar="[BIND:]LOCAL:HOST:REMOTE",
                   help="add -L (repeatable)")
    p.add_argument("--tunnel", action="store_true", help="add -CNg (port forward mode)")
    p.add_argument("remote_cmd", nargs="*",
                   help="remote command after --")

    p = cmd("tunnel", sshmod.cmd_tunnel, "open an SSH port-forward tunnel", ("forward",))
    p.add_argument("ident")
    p.add_argument("-L", "--forward", action="append", default=[],
                   metavar="[BIND:]LOCAL:HOST:REMOTE", help="forward spec (repeatable)")
    p.add_argument("--port", action="append", default=[], type=int,
                   help="shorthand for PORT:127.0.0.1:PORT")
    p.add_argument("--bind", help="bind address for --port/3-part forwards")
    p.add_argument("--password", help="SSH password (default: saved password)")
    p.add_argument("--identity", help="SSH private key")
    p.add_argument("--background", "-b", action="store_true", help="run in background")
    p.add_argument("--log", help="background log file")
    p.add_argument("--gateway", "-g", action="store_true", help="allow remote hosts (-g)")
    p.add_argument("--strict", action="store_true", help="keep strict host key checking")
    p.add_argument("--verbose", "-v", action="store_true")

    p = cmd("tunnels", sshmod.cmd_tunnels, "list or stop background tunnels")
    p.add_argument("tunnels_cmd", choices=["list", "kill"], nargs="?", default="list")
    p.add_argument("target", nargs="?", help="ident, pid, or all")
    p.add_argument("--no-prune", action="store_true")

    cmd("claw", cmds.cmd_claw, "show the instance claw/open URL")

    p = cmd("jlab", cmds.cmd_jlab, "JupyterLab operations on a running instance")
    p.add_argument("ident")
    p.add_argument("jlab_cmd", choices=[
        "doctor", "self-test", "status", "ls", "run", "sh",
        "put", "get", "stat", "mkdir", "term", "terms", "job", "jobs",
        "kernels", "clean",
    ])
    p.add_argument("rest", nargs=argparse.REMAINDER)

    p = cmd("exec", lambda a: cmds.cmd_run_or_exec(a, "sh"),
            "run a shell command via Jupyter")
    p.add_argument("ident")
    p.add_argument("code", nargs=argparse.REMAINDER)

    p = cmd("py", lambda a: cmds.cmd_run_or_exec(a, "run"), "run Python via Jupyter")
    p.add_argument("ident")
    p.add_argument("code", nargs=argparse.REMAINDER)

    p = cmd("alias", cmds.cmd_alias, "manage local instance aliases",
            ("aliases",))
    p.add_argument("alias_cmd",
                   choices=["list", "ls", "set", "rm", "remove"],
                   nargs="?", default="list")
    p.add_argument("alias_name", nargs="?")
    p.add_argument("alias_ref", nargs="?")

    p = cmd("self-test", cmds.cmd_self_test,
            "read-only config, auth, instance and alias check",
            ("check", "selftest"))
    p.add_argument("--deep", action="store_true",
                   help="also probe Jupyter on running instances")

    p = cmd("api-refresh", apirefresh.cmd_api_refresh,
            "probe read-only API contract and check drift",
            ("api-check", "apirefresh"))
    p.add_argument("--write", action="store_true",
                   help="rewrite the committed API baseline (review first)")

    p = cmd("doctor", cmds.cmd_doctor, "check auth, namespace and Jupyter")
    p.add_argument("ident", nargs="?")

    p = sub.add_parser("auth", help="manage stored credentials")
    add_common(p, hidden_defaults=True)
    auth_sub = p.add_subparsers(dest="auth_cmd", required=True)
    for name in ("status", "detect", "clear"):
        q = auth_sub.add_parser(name)
        add_common(q, hidden_defaults=True)
        if name == "clear":
            q.add_argument("--openapi", action="store_true",
                           help="clear the stored OpenAPI access token")
            q.add_argument("--all", action="store_true",
                           help="clear both cookie and access token")
        q.set_defaults(func=cmds.cmd_auth)
    q = auth_sub.add_parser("set")
    add_common(q, hidden_defaults=True)
    q.add_argument("--from-firefox", action="store_true")
    q.set_defaults(func=cmds.cmd_auth)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command in ("exec", "py") and isinstance(getattr(args, "code", None), list):
        args.code = " ".join(args.code)
    try:
        args.func(args)
        return 0
    except MoarkError as exc:
        info(f"moark: {exc}")
        return exc.code
    except KeyboardInterrupt:
        info("moark: interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
