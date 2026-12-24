---
name: moark
description: Operate 模力方舟 (moark.com) compute instances and their JupyterLab. Use for any mention of moark / 模力方舟 / /vm-.../lab URLs, or requests to list, start, stop, shutdown (关机，保留磁盘; prefer shutdown over destroy/删除/销毁 for idle instances), reboot, destroy GPU/CPU instances, order/rent a GPU instance (下单租卡/租用算力/创建订单), show SSH/Jupyter access, open SSH tunnels or port forwards, publish ports, auto-generate SSH passwords, run code or shell commands on an instance, upload/download files, check nvidia-smi/mx-smi/npu-smi, list available GPUs and prices, list available inference models and per-token pricing, check compute/wallet balance, manage API tokens, check inference usage stats/logs and billing orders, manage model hub and datasets, fine-tune models (training tasks, checkpoints), manage API pipelines (workflows), manage organization namespaces, teams, members, roles, quotas and invite links, or advance the compute dashboard (moark.com/<ns>/dashboard/compute/instances). Use the moark CLI instead of ad-hoc curl; for commands and file transfers inside an instance, prefer `moark ssh` first and fall back to `moark exec`/`jlab` only when SSH cannot be set up.
---

# Moark

CLI for the moark compute console plus the per-instance JupyterLab. Entry point
(also on PATH as `moark`):

```bash
M=~/.config/opencode/skills/moark/scripts/moark.py
```

Credentials: dashboard session cookie (full console) or official OpenAPI
access token (compute lifecycle, SSH/Jupyter). First run:

```bash
moark auth set --from-firefox     # or: moark auth set --session-token <value>
moark auth set --access-token <token>   # official OpenAPI v1 (MOARK_TOKEN)
moark doctor                      # verify auth, instance count, optional Jupyter
moark api-refresh                 # compare live API shapes with the baseline
moark api-refresh --write         # refresh references/api-contract.json
```

`--from-firefox` copies every moark.com cookie (session token, BEC, namespace),
not just the session token, so requests keep the browser's anti-bot context.
`--access-token` / `MOARK_TOKEN` calls `https://api.moark.com/v1` with
`Authorization: Bearer <token>` and covers: `instances`/`ls`, `show`, `start`,
`stop`, `reboot`, `ssh` metadata, `jupyter`, `jlab`/`exec`/`py` (via the
OpenAPI `jupyter-token` action). Everything else (ports, password, rm, gpus,
rent, balance, models, datasets, training, workflows, tokens, usage, logs, orders,
teems) requires the session cookie; when both are present the CLI uses the
access token for supported operations and falls back to the cookie for the
rest. `MOARK_MUTATION_DELAY` (default 0.6s) paces both paths.

## Execution preference: SSH first

For anything that runs **inside** an instance, prefer SSH over Jupyter
(`jlab`/`exec`/`py`):

- **Shell commands, logs, GPU checks, training, vLLM**: `moark ssh <ident> -- '<cmd>'`.
  It is much faster and lighter than `exec` (no per-command Jupyter kernel
  session spin-up/teardown), streams output as it happens, and supports a real
  TTY with `--shell` for interactive tools. Wrap long jobs in `nohup ... > log
  2>&1 &` (or `tmux`) and poll the log with subsequent `moark ssh` calls.
- **Files**: prefer the SSH path. Use `moark ssh <ident>` to print the endpoint
  (`ssh_user@ssh_host -p ssh_port`) and `moark passwd <ident> --show` for the
  saved password, then run `scp`, `sftp` or `rsync` with `sshpass -e` (or
  `--identity`). Avoid `jlab put/get` for large files: it goes through
  JSON/base64 and buffers the whole file in memory.
- **Fall back to `moark exec` / `jlab` only when SSH is not available**:
  no `sshpass` and no key, only an OpenAPI access token with no saved SSH
  password (password provisioning needs a session cookie), or you specifically
  need the structured `--json` envelope, Python-kernel execution (`moark py`),
  or the Jupyter job/terminal API. `exec` is functional but slower and buffers
  output.
- Interactive/long-lived sessions and port forwarding still use SSH:
  `moark ssh <ident> --shell`, `moark tunnel`.

## Instances

```bash
moark instances                   # table of all instances
moark instances --wide            # + VM id, SSH endpoint, machine
moark instances --status running --json
moark gpus                        # GPU models, idle/total, price
moark gpus --available            # only models with idle GPUs
moark gpus --machines             # per-machine rows (region, product id)
moark gpus --model 5090 --type gpu # --type cpu / all, --json
moark balance                     # 算力余额, cash, coupons (+scope/expiry)
moark models                      # available models + pricing, top 30 by calls
moark models --categories         # model categories and counts
moark models --category text-generation --sort price-low --all
moark models --search deepseek --limit 10
moark models --include-unavailable --json
moark show <ident>                # one instance, SSH command, Jupyter base
moark start <ident> [--no-gpu] [--wait]
moark stop <ident> [--wait]       # 关机 / shutdown: frees GPUs, keeps disks ~36h
moark reboot <ident>
moark rm <ident>                  # 销毁 / destroy (wipes disks); prompts for ident, -y skips
moark passwd <ident>              # auto-generate + set + save SSH password
moark passwd <ident> --show       # print saved password (--forget to delete)
moark ports <ident>               # list; `ports <ident> add 8188` / `rm 8188`
```

`ident` accepts the full ident, an id, or a unique prefix. `start` refuses when
idle GPUs are insufficient unless `--no-gpu` (CPU container) or `--force` is used.

### Shutdown vs destroy (关机 vs 销毁)

- **Stop/shutdown** (`moark stop <ident>`, aliases `shutdown`, `poweroff`, `off`;
  API `POST .../shutdown`) is the normal way to release an idle instance: it
  stops billing for compute, keeps the disks for ~36h, and can be resumed with
  `moark start <ident>`.
- **Destroy** (`moark rm <ident>`, alias `destroy`; API `DELETE .../instances/{id}`)
  is irreversible and wipes system and data disks. `rm` is not a shutdown; it
  prompts for the ident unless `-y` is given, and its refusal/safety text points
  to `moark stop`.
- `moark show <ident>` prints `retained` for stopped instances: the estimated
  auto-release time ~36h after shutdown. `stop` prints the same retention hint
  and a `moark start <ident> --wait` next step. Stopping an instance that
  started less than 2 minutes ago is guarded against risk control; pass
  `--force` to override.
- Stopped instances appear in `moark instances` with status `stopped`; run
  `moark stop <ident>` again is a no-op, not an error.

## Rent a GPU (下单租卡)

```bash
moark gpus --machines --available           # find product_id / machine_ident
moark rent images 148                       # image ids for that product
moark rent quote 148 --image 206            # price preview only (no order)
moark rent 148 --image 206 -y --wait        # pay-as-you-go order + wait for instance
moark rent 148 --billing daily --quantity 1 # prepaid: creates pending order + pay URL
moark rent 148 --quote --image "vllm"       # --quote/--dry-run = read-only price
```

`moark rent <product>` creates a compute-market order with
`product_id`, `image_id`, `gpu_num` (default 1, up to `gpu_idle`), `billing_type`
(`pay_as_you_go` default, or `daily`/`weekly`/`monthly`) and
`purchase_quantity` (forced to 1 for `pay_as_you_go`). The product can be a
`product_id`, `machine_ident` (or unique substring), or a unique GPU model name.
`--image` accepts an image id or keyword and defaults to the first available
image; `moark rent images <product>` lists ids. `--quote`/`--dry-run` (or
`moark rent quote ...`) only calls the price endpoint and never creates an order.

`pay_as_you_go` has ¥0 upfront and bills hourly from compute balance (check
`moark balance` first; it prints each compute coupon's `vendor` / `region` /
`hosts` scope from `/coupon/scope`). `moark rent quote` lists the active coupons
that cover the chosen product and refuses a pay-as-you-go order before calling
the server when no coupon covers it and cash balance is ¥0 (pick a covered
machine/region instead of assuming all C550 clusters share a coupon). A paid
order can use `--wait` to poll until the instance appears, then
`moark show <ident>` / `moark ssh <ident>`. Prepaid
(`daily`/`weekly`/`monthly`) orders may be covered by a compute coupon (`price`
becomes ¥0) or left `pending` when the upfront price is above ¥0; pay pending
orders through the dashboard URL printed by the CLI. Order
creation is a paid mutation: it needs `-y/--yes` (interactive confirmation in a
TTY otherwise) and a session cookie (the OpenAPI token cannot rent).

## SSH and tunnels

```bash
moark ssh <ident>                      # print ssh command
moark ssh <ident> --shell              # interactive
moark ssh <ident> -- nvidia-smi        # run one command
moark tunnel <ident>                   # forward 8188:127.0.0.1:8188 (blocks)
moark tunnel <ident> --port 8888 -b    # background tunnel for port 8888
moark tunnel <ident> --forward 9000:127.0.0.1:9000 -b
moark tunnels                          # list background tunnels
moark tunnels kill <ident|pid|all>     # stop them
```

The platform requires a per-instance SSH password before SSH works. You never
have to invent one: when no password is saved, `moark ssh` / `moark tunnel`
generates a policy-compliant password, sets it via the API, and stores it in
`~/.config/moark/config.json` (mode 0600). `moark passwd <ident>` forces a
fresh generated password; `--show` prints the saved one; `--forget` drops it.
Override with `--password`, `MOARK_SSH_PASSWORD`, or use `--identity <key>`.
Password auth requires `sshpass` (`apt install sshpass`); without it, use a key.
`<ident>` in the snippets is the instance ident (full, id, or unique prefix).

## Jupyter (fallback when SSH is unavailable)

Prefer `moark ssh` for command execution and file transfer; use these when SSH
cannot be provisioned or when you need Jupyter kernel/job APIs or `--json`.

```bash
moark jupyter <ident>                 # full /lab?token=... URL
moark jupyter <ident> --token-only
moark jlab <ident> doctor             # REST + kernel check
moark jlab <ident> self-test --json   # per-channel capability envelope
moark jlab <ident> ls /data
moark jlab <ident> stat /data/train.py
moark jlab <ident> mkdir /data/checkpoints
moark jlab <ident> sh 'nvidia-smi'
moark jlab <ident> run 'print(1+1)'
moark jlab <ident> term list | new dev | send dev 'pwd'
moark jlab <ident> term run 'echo hi' --json
moark jlab <ident> job start train1 'python train.py' --cwd /data
moark jlab <ident> job list | status train1 | logs train1 --tail 200
moark jlab <ident> job wait train1 --timeout 3600 --interval 5
moark jlab <ident> job cancel train1 | remove train1 | prune --older-than 604800
moark jlab <ident> put ./train.py /data/train.py
moark jlab <ident> put ./train.py /data/train.py --overwrite
moark jlab <ident> get /data/out.tar /tmp/out.tar
moark jlab <ident> kernels | clean
moark exec <ident> -- <shell command>  # shorthand for jlab sh
moark py <ident> -- <python code>      # shorthand for jlab run
```

Jupyter needs a `running` instance; with a session cookie the CLI fetches the
token through `GET /market/<ns>/instances/<id>/jupyter-token` (falling back to
the OpenAPI `GET /compute/instances/jupyter-token?ids=<id>` action only when the
access token is the sole credential), then builds
`http://<jupyter_host>:<port>/<vm_id>/lab?token=...`.

Inside-container execution now includes persistent named
terminals, recoverable detached jobs (PID/start-time/identity-marker/process-group
verified before cancel), SHA-256 verified transfers with atomic writes, and a
stable `--json` envelope (`schema_version`, `command`, `success`, `error`,
`data`). `put`/`get` refuse to overwrite an existing file unless `--overwrite`
is passed. These paths are offline-tested; live verification needs a running
instance because the account's instances were stopped during development.

- Stopping an instance (关机) frees GPUs and keeps disks for ~36h; only `rm`
  (销毁) wipes `/data` and the system disk.

## Aliases and preflight

```bash
moark alias set dev <ident>        # store a local name in the 0600 config
moark alias list
moark alias rm dev
moark start dev                    # aliases work for every instance selector
moark stop dev --wait
moark start --all --json           # multi-target lifecycle receipts
moark stop --all --wait
moark self-test [--deep]           # read-only auth/instance/alias preflight
```

`start`/`stop`/`reboot` accept `--all`, `-w/--wait`, `-t/--wait-timeout`, and
`start` accepts `-c/--no-gpu` / `--cpu-only`. `stop` (别名 `shutdown`,
`poweroff`, `off`) is the safe idle action; `rm`/`destroy` wipes disks. JSON mode
returns lifecycle receipts with `before`/`after`, `request_sent`,
`request_accepted`, `settled`, local aliases, and a suggested `next_step`.

## Tokens, usage, logs and orders

```bash
moark tokens list [--type access|app]             # masked table (default action)
moark tokens show <id|name>                       # full token + policy
moark tokens create my-app --type app --charge-types package,balance \
     --quota-limit 100 --quota-cycle monthly --expires 2027-01-01 \
     --model-whitelist 22551 --resources 2111
moark tokens update <id|name> --name new --expires never \
     --quota-limit 0 --no-auto-sync --charge-types package
moark tokens delete <id|name> [more...] -y
moark usage                                       # model summary, last 30 days
moark usage --days 7 --sort calls
moark usage operations [--operation <id|name>] [--model <id|name>]
moark usage daily [--operation 480] [--model Embedding] [--from --to]
moark logs [--days 7] [--from --to] [--model <id|name>] \
     [--token <id|name>]... [--operation <id|name>]... \
     [--status success|failed] [--service serverless] [--resource N] \
     [--creator <uid>] [--page 1] [--size 20]
moark orders [--status paid|refunded|pending|...] [--service-type market] \
     [--name <text>] [--resource N] [--creator UID] [--page --size]
moark orders show <ident>
```

Tokens: `--charge-types` accepts names (`package,coupon,balance,subscription`)
or ids (`0,1,2,4`); app tokens default to `package` only. `--quota-limit`
`0`/`never` clears the quota; `--quota-cycle none|daily|weekly|monthly`;
`--expires YYYY-MM-DD` expires at 23:59:59 UTC that day, ISO dates are
normalized to UTC, `never` clears expiry. `--model-whitelist` takes model ids.
The account's server currently keeps IP whitelists disabled even when sent
(`--ip-whitelist` still builds the required object list). `delete`/`rm` drops
access tokens; batch delete is done one-by-one.

Usage: default range is the last 30 days (`--days`/`--from`/`--to`), dates are
`YYYY-MM-DD`. `usage` rows are sorted by `--sort cost|calls|input|output|cache|name`.
`usage operations` lists per-operation call/success/fail/took/free/paid stats;
`usage daily` expands each operation's `daily_stats`, newest first. Filters
match by id or name substring client-side.

Logs: default last 7 days (same as the dashboard). `--model` is a model id or
name; `--token` takes token ids or names (repeatable/comma-separated);
`--operation` takes operation ids or name substrings; `--status` maps
`success→1`, `failed→0` (the API's status 0 is the failed row; 429 usually
means rate-limit). One log row shows time, trace id, token, model, API,
code, duration, TTFT, bytes, prompt/completion tokens and price.

Orders: list is the paid/refunded billing history from `/api/pay` with
server-side filters `status`, `service_types`, `name`, `resource`, `creator`.
`orders show <ident>` prints the order, its `price_detail` breakdown
(origin/amount/price/balance/coupons) and `props` (machine, image, instance).

## Models, datasets, fine-tuning and API pipelines

`moark models` without an action keeps its serverless pricing table (above).
With an action it drives the model hub: public marketplace, account models,
detail, tags, relations and CRUD.

```bash
moark models market <keywords> [--type base|lora] [--library ...] \
     [--language ...] [--license ...] [--tag-slug ...] \
     [--sort-field hot|downloads|likes|updatedAt] [--page 1] [--size 20]
moark models list [--type base|lora] [--sort-field ...] [--page --size]
moark models show <ns/name|name|id>
moark models create <project> --title <title> [--license ...] \
     [--visible public|private] [--model-type base|lora] [--base-model ns/name] \
     [--lfs-json <json>]
moark models update <id|name> [--name ...] [--visible public|private] \
     [--inference-switch ...]
moark models delete <id|name> [more...] -y
moark models tags <ns/name> [set <tag-id> ...]
moark models datasets <ns/name>          # datasets used by a model
moark models apps <ns/name>              # apps using a model
moark models eval <ns/name> [--support]   # evaluation data
```

Datasets mirror the model hub:

```bash
moark datasets market <keywords> [--license ...] [--language ...] \
     [--tag-slug ...] [--sort-field ...] [--page --size]
moark datasets list [--sort-field ...] [--page --size]
moark datasets show <ns/name|name|id>
moark datasets create <name> [--title ...] [--visible public|private]
moark datasets update <id|name> [--name ...] [--title ...] [--visible ...]
moark datasets delete <id|name> [more...] -y
moark datasets tags <ns/name> [set <tag-id> ...]
moark datasets models <ns/name> | apps <ns/name> | eval <ns/name>
```

Marketplace `sort_field` accepts `hot`, `downloads`, `likes`, `updatedAt`.
Model `--type` is `base` or `lora`; model filters `library`, `language`,
`license`, `tag_slug` and `keywords` work server-side (`dataset` is ignored).
There is no list pagination beyond `--page/--size`. Detail endpoints are
`/{ns}/model/{name}` and `/{ns}/dataset/{name}` (name, not id). Unknown
unqualified names are searched in your account first, then the public
marketplace; duplicate public hits return an ambiguity list so pass `ns/name`.
Tag `set` sends a JSON array of tag ids.

Model/dataset create and update follow the dashboard payloads (model:
`project/title/license/visible/model_type`, plus `parent_model_path` and `lfs`
for `lora`; dataset: full record with `/userinfo` ids). On the live account
model create currently fails server-side (`can't get Gitee AccessToken`) and
dataset create returns no record; update/delete use full-record `PATCH` and
query `id` `DELETE`. So treat model/dataset mutations as best-effort and check
`list` afterwards.

Model fine-tuning (`training`, aliases `train`):

```bash
moark training list [--creator <uid>] [--page --size]
moark training show <task-id|name>
moark training create <name> [--type image_generate] [--compute-id ...]
moark training update <task> [--base-model ns/name] \
     [--training-type sdxl_lora] [--instance-prompt ...] \
     [--params-json <json>] [--dataset-params-json <json>] \
     [--step N] [--category image_generate]
moark training delete <task> [more...] -y
moark training set-status <task> <status>   # status alias
moark training token <task>                 # storage token (ak/sk/endpoint)
moark training log <task> [--tail 100]
moark training checkpoints <task> [--page --size]
moark training save-checkpoint <task> <cp> <project> [--title ...] \
     [--visible public|private] [--license ...]
moark training save-checkpoint-model <task> <cp> <project> --base-model ns/name \
     [--title ...] [--visible ...] [--license ...]
moark training images <task> | image <task> <image-id>
moark training texts <task>
moark training image-process-result <task> | text-process-result <task>
moark training text-add <task> --body-json <json> | text-delete | text-process
moark training image-update <task> --body-json <json>
moark training image-caption <task> <image-id> --caption <text>
moark training image-append-captions <task> [--body-json <json>]
moark training image-process <task> [--body-json <json>]
moark training swanlab <task> --body-json <json>
```

Status values: `PREPARING`, `PAY_PENDING`, `QUEUED`, `ENV_PREPARE`,
`ENV_PREPARE_ERROR`, `TRAINING`, `PAUSED`, `DONE`, `ERROR`, `STOOPED`.
Fine-tuning types: `z_image_lora`, `z_image_lora_dreambooth`, `flux_lora`,
`flux_lora_dreambooth`, `sdxl_lora`, `sdxl_lora_dreambooth`,
`qwen_image_lora`, `qwen_image_lora_dreambooth`, `lmm_sft`, `llm_grpo`.
`set-status` posts `{status}` to `.../update-status` (fresh tasks may reject
with "任务状态已变更"); `log` on a fresh task may return 400 resource-not-exist.
Image/text dataset mutations need raw dashboard payloads (`--body-json`), which
depend on upload flows; the CLI sends them as-is.

API pipelines (`workflows`, aliases `workflow`, `pipelines`, `pipeline`, `wfs`):

```bash
moark workflows list [--creator <uid>] [--page --size]
moark workflows show <ident|id|name>        # metadata + draft nodes/edges
moark workflows create <name> [--description <text>]
moark workflows update <ident> [--name ...] [--description ...]
moark workflows delete <ident> [more...] -y
moark workflows draft <ident>
moark workflows save-draft <ident> --body-file <json>
moark workflows save-draft <ident> --nodes-json <json> --edges-json <json>
moark workflows publish <ident>             # --status shows publish status
moark workflows historys <ident>
moark workflows logs <ident> [log-id] [--page --size]
moark workflows node-execution <ident> <node-id>
moark workflows demo                       # built-in demo workflows
moark workflows param-templates --path <path> --operation-id <id> \
     [--model <name>]
moark workflows param-template <template-id>
moark workflows delete-version <ident> <version> [-y]
```

The API spelling is `workflow`, `draft`, `historys`. Single-workflow GET is
not supported (405), so `show` joins the list record with `/draft`. `PUT`
must carry `name` (the CLI reuses the current name when only `--description`
is given). A draft body is `{edges, nodes}`; node types include `start`,
`end`, `model` (model nodes carry `operation_id`, `operation_path`,
`model.name`). `GET /publish` before publishing returns 400. `param-templates`
requires all of `path`, `operation_id`, `model` (use `""` for model).

## Teams and organization

Organization/team APIs live under an organization namespace (`account_type: 2`),
for example `exampleorg`; the personal namespace (`account_type: 1`) returns
HTTP 403 无操作权限. `moark teems` auto-discovers enabled organizations when
there is one; otherwise pass `--namespace <org>`.

```bash
moark teems orgs                          # namespaces + which are organizations
moark teems                               # teams list (alias: ls)
moark teems show <team>                   # team detail (id or name substring)
moark teems create "data team" --leader exampleuser --members 100001,alice
moark teems update <team> [new-name] [--leader <member>] [--members a,b]
moark teems members [--team <team>] [--role owner|admin|member] \
     [--status enable|disable|all] [--keyword <text>] [--page --perpage]
moark teems member <user-id|username>     # detail incl. quota
moark teems add-member <team> <member>    # add to team
moark teems remove-member <team> <member> # remove from team
moark teems leader <team> <member>        # set team leader
moark teems clear-leader <team>           # unset team leader
moark teems role <member> owner|admin|member
moark teems status <member> enable|disable
moark teems remark <member> <remark-name>
moark teems kick-member <member> [-y]     # remove from organization (confirm)
moark teems quota                         # organization member-quota settings
moark teems quota set --quota-enabled --apply-disabled --monthly-quota 100
moark teems member-quota                  # your own quota under this org
moark teems member-quota <member>         # a member's quota
moark teems member-quota set <member>... --base-quota-source organization
moark teems member-quota set <member>... --base-quota-source personal \
     --personal-quota 50
moark teems team-quota <team>             # team quota (read)
moark teems team-quota set <team> --monthly-quota 100   # or organization/-1
moark teems settings                      # org info + quota
moark teems settings set --name <name> [--details ...] [--homepage URL]
moark teems model-config [services [keyword]]   # org model limit + services
moark teems model-config set --model-limit-mode all|custom [--service-ids 1,2]
moark teems member-default-config         # default model limit/quota for members
moark teems member-default-config set --model-limit-mode organization|custom \
     [--service-ids 1,2] [--monthly-quota N]
moark teems team-model-config <team>      # team model limit
moark teems team-model-config <team> set --model-limit-mode organization|custom \
     [--service-ids 1,2]
moark teems invite [--role member|admin]  # invite link
moark teems applies [--status pending|approoved|rejected|all]
moark teems verify-code --scene QUIT_ORG|TRANSFER_ORG|DISSOLVE_ORG
moark teems transfer-owner <member> --code <code>   # verify-code first
moark teems dissolve --code <code> [-y]   # destructive, asks to type namespace
```

`update` sends the complete team body: omitted `--members` keeps the current
team members, `--members ""` clears them; omitted `--leader` leaves the leader
alone; a new name is taken from the second positional argument. Member filters
accept a name substring or id. `--json` dumps raw API data for every action.
Organization mutations are invasive: `create` cannot be undone because the
platform exposes no team-delete endpoint, and owner transfer / dissolve need
a verification code and affect the whole organization. Team quota
`organization` (or `-1`) means inherit the organization quota; personal base
quota requires `--personal-quota`.

## Notes

- All commands accept `--json`; auth/API problems exit 2, remote execution
  errors exit 3.
- Requests mimic Chrome (UA, sec-fetch headers, Origin/Referer) and mutations
  are paced by `MOARK_MUTATION_DELAY` (default 0.6s). Do not script start/stop
  in a tight loop. If the API mentions `风控`/`安全`, open the dashboard in the
  browser once and re-run `moark auth set --from-firefox`.
- Only `/data` and `/root` survive image changes; instance destruction wipes all.
- The old env-var client still works for a single instance:
  `JLAB_URL=... JLAB_TOKEN=... jlab.py doctor` (see `scripts/jlab.py`).
- Platform/API details, status names, GPU tools, port rules and Firefox token
  recovery: read `references/details.md`.
