<p align="center">
  <img src="https://moark.com/design/logo-1x1.jpg" alt="模力方舟（Gitee AI）" width="180">
</p>

<h1 align="center">Moark CLI Skill</h1>

> Logo 归模力方舟（Gitee AI）所有，仅用于标识本工具所服务的平台。

Operate **模力方舟 (moark.com)** from one command-line tool: compute instances,
GPU/CPU containers, wallet and GPUs, JupyterLab, SSH/tunnels, model hub and
datasets, fine-tuning tasks, API workflows, API tokens, usage, logs, billing
orders, and organization/team administration.

> **中文简介**：这是 moark.com 控制台的命令行 Skill，覆盖实例/GPU/余额、
> 开关机（关机保留磁盘 ~36h，销毁才清盘）、JupyterLab 与 SSH 隧道、模型与
> 数据集市场、模型微调、API 流水线、Token、用量、日志、订单以及组织/团队管理。
> 它与 agent skill 入口 [`SKILL.md`](SKILL.md) 配套使用；本文档说明安装、
> 能力界线与发布状态。

## 目录

- [产品价值](#产品价值)
- [两种连接凭据](#两种连接凭据)
- [API 契约刷新](#api-contract-refresh)
- [安装](#install)
- [快速上手](#quick-tour)
- [安全与隐私](#safety-and-privacy)
- [已知限制](#known-limitations-release-status)
- [测试](#tests)

## 产品价值

- **少切换**：算力、JupyterLab、SSH、模型、数据、训练、账单和团队管理集中在一个入口。
- **关机不丢盘**：`moark stop` / `moark shutdown` 释放算力并保留磁盘约 36h，可随时 `moark start` 恢复；`moark rm` 才永久销毁并清盘。
- **SSH 优先**：实例内执行命令、查看日志、传输文件优先走 SSH（更低延迟、实时流式输出），Jupyter `exec`/`jlab` 作为无法配置 SSH 时的回退。
- **少等待**：开机、停止、重启可以批量执行并等待结果，不必逐台盯控制台。
- **少丢结果**：长任务在远端持续运行，断线后可继续查看状态、日志和产物。
- **少操心凭据**：连接信息自动识别，凭据保存在本机，输出默认脱敏。
- **更可控**：删除和变更需要确认，批量操作有回执，团队与配额视图清晰可查。

### 两种连接凭据

Both kinds of credentials work:

- **Session cookie** (`--cookie`, `--session-token`, `MOARK_COOKIE`, config or
  Firefox) for everything the dashboard API exposes.
- **Official OpenAPI access token** (`--access-token <token>` or
  `MOARK_TOKEN`, default base `https://api.moark.com/v1`) for:
  `instances`/`ls`, `show`, `start`, `stop`, `reboot`, SSH metadata, `jupyter`,
  `jlab`, `exec` and `py`.

When both are configured, the CLI uses the access token for compute
lifecycle and the cookie for the rest. With only the access token, commands
outside that list fail with an explicit session-cookie hint. Create an access
token in the dashboard under Settings -> Access Tokens:

```bash
moark auth set --access-token <token>   # validates GET /compute/instances
moark auth status                       # shows cookie/token presence (masked)
moark auth clear --openapi             # or --all for both credential types
export MOARK_TOKEN=<token>              # env-only alternative
moark instances --json                  # runs through OpenAPI v1
```

OpenAPI v1 has no destroy, ports, password, GPU catalog, wallet or model-hub
endpoints; those still need the session cookie. `jupyter-token` for the
access-token-only path uses `GET /compute/instances/jupyter-token?ids=<id>`
(route recognized; success response is best-effort until verified on a running
instance — SSH metadata itself is live-verified from `/compute/instances`).

## API contract refresh

The CLI ships a read-only contract probe so the reverse-engineered API snapshot
can be refreshed without reading endpoint values into the repo:

```bash
moark api-refresh                 # compare live GET shapes with the baseline
moark api-refresh --json          # machine-readable report + drift
moark api-refresh --write         # refresh references/api-contract.json
```

It records only endpoint names, field names, response types and counts — never
cookies, tokens, instance identifiers or response values. Endpoints requiring a
credential type that is not configured are reported as `skipped` rather than
treated as failures. A scheduled GitHub Actions workflow runs the offline tests
on every schedule and, when repository secrets `MOARK_COOKIE` or `MOARK_TOKEN`
are configured, also runs the live probe.

## Install

### Recommended: skill installer

```bash
# Add to the current project
npx skills add bluemoon-o2/moark-skill --skill moark -a opencode -y

# Or install globally for all projects
npx skills add bluemoon-o2/moark-skill --skill moark -a opencode -g -y
```

Preview the available skill first with:

```bash
npx skills add bluemoon-o2/moark-skill --list
```

### Manual install

### Prerequisites

- Linux or macOS shell; **stock CPython 3.12+** with no third-party packages.
- Verified with `python3.12 -S -E` (no site-packages, no environment overrides):
  152/152 tests pass and `moark --version` works. Only standard-library modules
  are imported.
- Optional: Firefox browser for `moark auth set --from-firefox`; `sshpass` for
  password-based SSH auth (`apt install sshpass`); `clang`-style SSH identity
  support with `--identity`.

### One-command install

```bash
cd moark-skill
./install.sh
```

The installer:

1. verifies `python3` and the required runtime modules;
2. copies `scripts/`, `references/`, `tests/`, `SKILL.md`, `README.md`,
   `LICENSE` and `manifest.json`
   to `${MOARK_SKILL_DIR:-$HOME/.config/opencode/skills/moark}`;
3. writes the `moark` wrapper to `${MOARK_BIN_DIR:-$HOME/.local/bin}/moark`;
4. creates `~/.config/moark` if it is missing.

Overrides: `MOARK_SKILL_DIR`, `MOARK_BIN_DIR`, `MOARK_PYTHON`.
Re-running is safe; existing `~/.config/moark/config.json` is never touched.

### First run

```bash
moark auth set --from-firefox      # or: moark auth set --session-token <value>
moark auth set --access-token <t>  # official OpenAPI v1 access token
moark doctor                       # auth, namespace/instances, optional Jupyter
```

Credentials are resolved in this order: flags → environment
(`MOARK_COOKIE`, `MOARK_SESSION_TOKEN`, `MOARK_TOKEN`, `MOARK_ACCESS_TOKEN`) →
`~/.config/moark/config.json` (mode 0600) → Firefox (only when no access token
is present). `--from-firefox` copies **all** moark.com cookies, not only the
session token, so requests keep the browser's anti-bot context.

## Quick tour

```bash
# Instances, GPUs and wallet
moark instances [--wide] [--status running] [--json]
moark gpus [--available] [--machines] [--model 5090]
moark rent images 148                                   # image ids for a product
moark rent quote 148 --image 206                        # price only, no order
moark rent 148 --image 206 -y --wait                    # order (pay-as-you-go) + wait
moark rent 148 --billing daily --quantity 1             # prepaid order + pay URL
moark balance                                           # includes coupon vendor/region/host scope
moark show <ident>
moark start <ident> | stop <ident> | reboot <ident>
moark shutdown <ident>              # alias of stop (关机保留磁盘 ~36h, 非删除)
moark rm <ident> -y                 # 销毁 (destroy) and permanently wipe disks
moark alias set dev <ident> && moark start dev --wait   # alias + wait
moark start --all --json | stop --all --wait             # multi-target receipts
moark self-test [--deep]                                 # read-only preflight

# SSH and tunnels (preferred for commands/files; auto password when missing)
moark ssh <ident>
moark ssh <ident> -- nvidia-smi
moark passwd <ident> --show          # for scp/rsync/sftp over ssh
moark tunnel <ident> --port 8188 -b
moark tunnels | tunnels kill <ident|pid|all>

# JupyterLab and files (fallback when SSH cannot be provisioned)
moark jupyter <ident>
moark jlab <ident> doctor | self-test --json
moark jlab <ident> ls /data | stat /data/train.py | mkdir /data/checkpoints
moark jlab <ident> sh 'nvidia-smi'
moark jlab <ident> term list | term new dev | term send dev 'pwd'
moark jlab <ident> job start train1 'python train.py' --cwd /data
moark jlab <ident> job list | status train1 | logs train1 --tail 200
moark jlab <ident> job wait train1 --timeout 3600 --json
moark jlab <ident> job cancel train1 | remove train1 | prune --older-than 604800
moark jlab <ident> put ./train.py /data/train.py --overwrite
moark jlab <ident> get /data/out.tar /tmp/out.tar

# Model hub, datasets and pricing
moark models                      # serverless pricing table (default action)
moark models market deepseek --type lora --sort-field hot
moark models list | show fbilj/deepseek | tags <ns/name>
moark models datasets|apps|eval <ns/name>
moark datasets market cats --license mit --sort-field downloads
moark datasets list | show <ns/name> | tags <ns/name>

# Model fine-tuning (training tasks)
moark training list | show <task> | create <name>
moark training update <task> --base-model hf-models/SDXL \
     --training-type sdxl_lora --instance-prompt "a cat" --step 1
moark training token <task> | log <task> | checkpoints <task>
moark training images <task> | texts <task> | delete <task> -y

# API pipelines (workflows)
moark workflows list | show <ident> | create <name> --description "..."
moark workflows draft <ident> | save-draft <ident> --body-file draft.json
moark workflows publish <ident> [--status]
moark workflows historys|logs <ident> | demo | param-templates --path ... --operation-id 0 --model ""

# Tokens, usage, logs and orders
moark tokens list | show <id|name> | create ... | update ... | delete ... -y
moark usage [--days 7] | usage operations | usage daily
moark logs [--days 7] [--status success|failed] [--model ...] [--token ...]
moark orders [--status paid] | orders show <ident>

# Organization, teams and members (need an organization namespace)
moark teems orgs | teems | teems show <team> | teems members
moark teems quota | teems settings | teems invite
```

`ident` accepts the full ident, an id, or a unique prefix. Every command
accepts `--json`; auth/API errors exit 2 and remote execution errors exit 3.
`moark stop` (aliases `shutdown`/`poweroff`/`off`) shuts an instance down,
releases its GPUs and keeps the disks for ~36h (resume with `moark start`);
`moark rm` (alias `destroy`) destroys it and wipes the disks. `moark show`
prints the `retained` auto-release time for a stopped instance, and
`moark rent` places a compute-market order (`--quote` only previews price;
`-y` confirms; `--wait` waits for a paid instance to appear; prepaid orders
print a dashboard payment URL). Full command reference and API constraints:
[`SKILL.md`](SKILL.md) and [`references/details.md`](references/details.md).

## Safety and privacy

- Use this CLI only with your **own** moark account and respect moark.com's
  terms. It does not bypass authentication or rate limiting.
- `~/.config/moark/config.json` contains your session cookie and saved SSH
  passwords in mode `0600`; keep it private and never commit it.
- Request pacing is intentional; do not script start/stop loops. If the API
  mentions `风控`/`安全`, open the dashboard once and refresh cookies with
  `moark auth set --from-firefox`.
- Destructive commands (instance removal/销毁, token/model/dataset/training/workflow
  deletion, org dissolve) ask for confirmation unless `-y` is passed. Instance
  removal wipes disks permanently; to just stop billing and keep disks for
  ~36h, use `moark stop <ident>` (alias `moark shutdown`).
- Organization mutations are invasive: team create is irreversible on the
  current API (no team-delete endpoint), and owner transfer / dissolve need a
  verification code.

## Known limitations (release status)

1. **Model/dataset mutation caveat** — live model create fails server-side
   (`can't get Gitee AccessToken`); account dataset create returns no record.
   Update/delete payloads are implemented and offline-tested but best-effort.
2. **API freshness** — this is a reverse-engineered, live-verified snapshot
   of the moark API. There is no docs-retrieval/freshness mechanism yet; add
   contract tests or a refresh procedure for long-term maintenance.
3. **Organization team delete** — the platform exposes no team-delete
   endpoint, so `teems create` is effectively permanent.
4. Some rarely used mutation payloads are inferred from the dashboard schema
   and noted as such in `references/details.md`.
5. Terminals, detached jobs and transfer verification are offline-tested; the
   account had no running instance for live WebSocket/job verification.

## Tests

```bash
cd moark-skill
python3 -m unittest discover -s tests
# Ran 152 tests ... OK
```

The tests are offline (fake HTTP client) and can run without cookies or
network access. The stock-runtime check is:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" /usr/bin/python3.12 -S -E \
    -m unittest discover -s tests
```

API constraints are recorded in `references/details.md`.

## License

MIT — see [`LICENSE`](LICENSE).
