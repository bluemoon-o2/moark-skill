# Moark CLI details (read only when needed)

Entry points:

```bash
M=~/.config/opencode/skills/moark/scripts/moark.py   # console + Jupyter CLI
J=~/.config/opencode/skills/moark/scripts/jlab.py    # standalone Jupyter client
```

## Authentication

The dashboard API lives at `https://moark.com/api/base` and authenticates with
the NextAuth session cookie plus moark's other browser cookies:

```
__Secure-next-auth.session-token=<uuid>
BEC=<bot-challenge token>            # needed for risk-control checks
dashboardDefaultNamespace=<ns>
```

`moark auth set --from-firefox` copies **all** moark.com/ai.gitee.com cookies
(session token first) so requests carry the same anti-bot context as the
browser. Re-run it whenever the dashboard warns about risk control or the
cookie expires. You can also point `--cookie` at a full `Cookie:` header.

Cookie resolution order: `--cookie` / `--session-token` / `--cookie-file`,
`MOARK_COOKIE` / `MOARK_SESSION_TOKEN`, `~/.config/moark/config.json`
(`moark auth set`), then Firefox. `moark auth set --from-firefox` stores the
cookie with mode 0600. Expired/absent cookie returns HTTP 401.

### Official OpenAPI access token

The dashboard also issues access tokens under Settings -> Access Tokens. Pass
one with `--access-token <token>` or `MOARK_TOKEN` (alias `MOARK_ACCESS_TOKEN`),
or store it with `moark auth set --access-token <token>` (config key
`access_token`, mode 0600). The API base defaults to
`https://api.moark.com/v1` (`--access-base` / `MOARK_OPENAPI_BASE`) and sends
`Authorization: Bearer <token>`.

OpenAPI v1 (live-verified list; lifecycle shapes cross-checked against the
official compute API contract):

- `GET /compute/instances` and `?ids=<id,id>` -> list with `id` (the CLI maps
  it to `ident`), `status`, `gpu_model`, `gpu_num`, `billing_type`,
  `created_at`, `updated_at`, `started_at`, `stopped_at`, `ssh_props`.
- `POST /compute/instances/start?ids=<id>&with_gpu=true|false`
- `POST /compute/instances/shutdown?ids=<id>` (shutdown/关机: releases compute,
  keeps disks ~36h; resume with start)
- `POST /compute/instances/reboot?ids=<id>`
- `GET /compute/instances/jupyter-token?ids=<id>` (route recognized; returns a
  structured `success:false` error while the instance is stopped; success
  response parsing accepts `jupyter_token`/`token` fields and is best-effort
  until verified on a running instance).

Crendials resolution: access token `--access-token` -> `MOARK_TOKEN` /
`MOARK_ACCESS_TOKEN` -> config. Cookie resolution is unchanged; Firefox is only
sniffed when no access token is present. With both cookie and token, the CLI
uses OpenAPI for the operations above and the dashboard cookie for everything
else. With only the access token, `instances`/`ls`, `show`, `start`, `stop`,
`reboot`, `ssh` (metadata; auto password provisioning needs a cookie or a
saved/`--password`/`--identity` credential), `jupyter`, `jlab`, `exec` and `py`
work; other commands fail with an explicit session-cookie message. OpenAPI has
no destroy, ports, password, GPU catalog, wallet or model-hub endpoints.
`--creator` filtering on `instances` needs the session cookie because OpenAPI
records carry no creator field.

### Browser fidelity and risk control

Requests are sent with a full Chrome profile, not a bare API client:
Chrome UA, `sec-ch-ua`, `sec-fetch-dest/mode/site`, `Origin`, a per-namespace
`Referer`, `Accept-Language`, and gzip/deflate decoding. Mutating requests
(POST/PATCH/DELETE) are paced by `MOARK_MUTATION_DELAY` seconds (default 0.6)
so start/stop/reboot bursts do not look automated. If a response contains
`风控`/`安全`, the CLI prints an explicit hint instead of retrying blindly.
Still avoid start→stop loops and repeated failed calls; open the dashboard in
the browser once and refresh the cookies with `--from-firefox`.

Namespace defaults to `/userinfo`'s `namespace_path`; override with
`--namespace` or `MOARK_NAMESPACE`.

### Token recovery from local Firefox

Jupyter tokens often remain in Firefox history even after JS strips `?token=`
from the address bar. History is unencrypted; cookies are plaintext in
`cookies.sqlite` too.

```bash
SRC=~/snap/firefox/common/.mozilla/firefox/<profile>   # or ~/.mozilla/firefox/<profile>
mkdir -p /tmp/ff-lookup && cp "$SRC"/places.sqlite* /tmp/ff-lookup/
python3 - <<'PY'
import sqlite3
con = sqlite3.connect('file:/tmp/ff-lookup/places.sqlite?mode=ro', uri=True)
for (url,) in con.execute("SELECT url FROM moz_places WHERE url LIKE '%token=%'"):
    print(url)
PY
rm -rf /tmp/ff-lookup
```

A running Firefox locks the DB, hence the copy. Only read the token URL; do not
dump saved passwords.

## Console API used by the CLI

All paths are under `/api/base`; namespace = `{ns}`.

| Method + path | Purpose |
|---|---|
| GET `/userinfo` | current user, `namespace_path` |
| GET `/market/{ns}/instances` | list instances (`?creator=<id>`) |
| GET `/market/{ns}/instances/{id}` | (not used; CLI filters the list) |
| POST `/market/{ns}/instances/{id}/start-with-gpu` | power on with GPUs |
| POST `/market/{ns}/instances/{id}/start-without-gpu` | CPU-only start |
| POST `/market/{ns}/instances/{id}/shutdown` | power off / shutdown (关机; disks kept ~36h, no compute billing) |
| POST `/market/{ns}/instances/{id}/reboot` | reboot |
| DELETE `/market/{ns}/instances/{id}` | destroy (销毁, irreversible; disks wiped) |
| PATCH `/market/{ns}/instances/{id}/password` | body `{"password": "..."}` |
| PATCH `/market/{ns}/instances/{id}/image` | body `{"image_id": N}` |
| GET `/market/{ns}/instances/{id}/jupyter-token` | plain-text token |
| GET `/market/{ns}/instances/{id}/ports` | list published ports |
| POST `/market/{ns}/instances/{id}/ports` | body `[{"port":8188,"protocol":"HTTP"}]` |
| DELETE `/market/{ns}/instances/{id}/ports?port=8188` | remove a port |
| GET `/market/{ns}/instances/{id}/subscription` | GPU subscription |
| POST/DELETE `.../subscription` | create/cancel timed GPU reservation |
| GET `/market/gpus` | GPU model catalog (`gpu_model`, `vendor_label`, `vram`, `cpu`) |
| GET `/market/products` | machine products (`page`, `size`; default 10, total ~90) |
| GET `/market/product/{product_id}` | one machine product (fresh `gpu_idle`, prices, `product_type`) |
| GET `/market/images` | image tree (`vendor`, `region`) used when renting |
| GET `/market/machines/gpus` | catalog with vendor logos |
| GET `/market/vendors`, `/market/zones` | vendor / zone labels |
| GET `/market/{ns}/instances/claw-url` | claw/open URL |
| GET `/market/instances/sync-status?ids=1&ids=2` | refresh pending states |
| GET `/api/pay/{ns}/wallet` | 算力余额 `coupon_compute_balance`, `balance`, coupons, credit |
| GET `/api/pay/{ns}/asset-overview` | balances + compute/cash coupon breakdown |
| GET `/api/pay/{ns}/credit` | credit overview |
| GET `/api/pay/{ns}/coupons?status=...&size=...` | coupons list; compute coupons carry `ident`, `vendor`, `region` |
| GET `/api/pay/{ns}/coupon/scope?ident=` | `{coupon_scope, vendor, region, hosts}` restriction for one coupon |
| GET `/api/pay/{ns}/services?type=serverless&status=1&size=1000&available_only=true&include_discount_details=true` | available inference models, tags, `operation_summary` pricing, `discount_summary`, `total_calls` |
| GET `/api/base/tags?category_slugs=serverless-service` | model category tabs (`id`, `slug`, `name`, `sort_order`) |
| GET `/api/base/tags?category_slugs=billing-unit` | billing unit tags (`0` = 次, `1216` = 百万Token, `1264` = 秒, ...) |
| GET `/api/base/{ns}/tokens` | list tokens (token keys are masked in the list) |
| GET `/api/base/{ns}/tokens/{id}` | one token with full key |
| POST `/api/base/{ns}/tokens` | create token |
| PATCH `/api/base/{ns}/tokens` | update token (`{id, ...partial}`) |
| DELETE `/api/base/{ns}/tokens?id=<id>` | delete token (batch: `POST .../tokens/batch`) |
| GET `/api/base/{ns}/inference-log/operation-summary` | usage summary per model (`from_date`, `to_date`) |
| GET `/api/base/{ns}/inference-log/operation-stats` | per-operation totals + `daily_stats` (`from_date`, `to_date`) |
| GET `/api/base/{ns}/inference-log/operation-daily` | daily rows (`operation_ids` repeated, `from_date`, `to_date`) |
| GET `/api/base/{ns}/inference-logs` | request logs (`service`, `resource`, `operation_ids`, `status`, `from_date`, `to_date`, `token`, `page`, `size`, `model`; arrays repeated) |
| GET `/api/pay/{ns}/users/me/service/operations` | model catalogue with operations (`id`, `name`, `unit_tag`, `price`) — used to resolve log filters by name |
| GET `/api/pay/{ns}/orders` | order list (`status`, `service_types`, `name`, `resource`, `creator`, `page`, `size`) |
| GET `/api/pay/{ns}/order?ident=` | one order incl. `price_detail` |
| POST `/api/pay/{ns}/order/price` | compute-market price quote (same body as order create) |
| POST `/api/pay/{ns}/orders` | create a compute-market order -> `{ident, status}` |
| POST `/api/pay/{ns}/order?ident=...&type=...` | select payment (alipay/wepay/stripe) |

The wallet and model-catalog APIs live on `/api/pay` (not `/api/base`);
`moark balance` / `moark models` swap the base automatically. Balance fields
from `/wallet`: `balance` = cash, `coupon_compute_balance` = 算力余额 (sum of
compute coupons), `coupon_cash_balance` = cash coupons, `credit_overview` =
credit line, and `/asset-overview` lists individual coupons with `balance`
and `expired_at`. `/coupons` adds each coupon's `ident`, `vendor`, `region`
and `remark`; `/coupon/scope?ident=` returns the authoritative restriction
`{coupon_scope, vendor, region, hosts}` (comma-separated vendor/region codes
and a host list; `coupon_scope: false` means unrestricted). A compute coupon
only funds orders whose product `vendor`, `region` and `machine_ident` all
match the scope — for example one C550 coupon may cover only
`gitee-xili-arm-vms / xili-metax-node03` while other C550 clusters
(`metax-vms-ygf / cloud-factory-metax-c550-node0x`) need a different coupon.
`moark balance` prints this scope; `moark rent` lists covering coupons and
blocks a pay-as-you-go order when none match and cash balance is 0.

`/services` powers `moark models`: drop `available_only` to also see models
with no callable operations (207 rows / 233 total vs 182 available). The
dashboard only shows items with `operation_summary.operation_count > 0`.
Each item has `ident`, `name`, `props.owned_by`, `tags` (match tag ids against
the `serverless-service` category list for its category), `total_calls`,
`created_at`, `operation_summary`, `discount_summary`, `model_info`. Pricing
comes from `operation_summary`: token-billed models expose
`min/max_input_million_tokens_price` and `min/max_output_million_tokens_price`;
other models use `min_price` / `max_price` and `unit_tag` (fallback 0 = 次);
`discount_summary.minimum_effective_discount_factor` (<1) is the applied
discount (e.g. 0.8 = 8折). A model priced 0 everywhere is free.

## Tokens

Tokens are `access` (user-facing, full charge types) or `app` (app key,
only `package` by default). List rows are masked; `tokens show` fetches the
full key. Fields: `id`, `name`, `type`, `token`, `perm`, `status`,
`usage_scenario` (`trial` / `paid`), `billing_preference`
(`TOKEN_FIRST` / `PER_CALL_FIRST`; the API field name is misspelled
`billing_preference`), `quota_limit`, `quota_cycle` (`none|daily|weekly|monthly`),
`used_quota`, `expired_at` (ms), `charge_types` (`0` package, `1` coupon,
`2` balance, `4` subscription), `resources` + `resources_grant_type`
(`all` / `partial`), `auto_sync_new_resources`, `model_whitelist_status` /
`model_whitelist` (model ids), `ip_whitelist_status` / `ip_whitelist`,
`created_at`, `updated_at`, `creator_name`.

- Create/PATCH accept `expired_at` as an ISO UTC string (e.g.
  `2027-01-01T00:00:00Z`) or null; the API stores/returns ms. A date-only
  `YYYY-MM-DD` means 23:59:59 UTC on that day. PATCH `expired_at: null` clears it.
- `quota_limit: null` + `quota_cycle: "none"` clears the quota; `quota_limit: 0`
  is also sent as null by the CLI.
- API charge-type ids: `0`=package (套餐), `1`=coupon (代金券), `2`=balance
  (余额), `4`=subscription (订阅); at least one is required by the UI.
- IP whitlelist entries **must be objects** `{cidr, remark}`; plain strings
  return HTTP 400 `请求参数 'ip_whitelist[0]' 类型错误，应为对象`. In testing,
  the account's server also forced `ip_whitelist_status: "disabled"` and
  `ip_whitelist: []` even with valid objects and `"enabled"`, so the CLI
  sends the right shape but the feature may stay disabled server-side.
- There is no single-token rename endpoint; update uses PATCH with `{id,...}`.
  Batch delete exists (`POST /{ns}/tokens/batch`) but the CLI deletes one-by-one.
- Usage summary row keys: `model_name`, `api_type`, `call_count`,
  `input_tokens`, `output_tokens`, `cache_hit_tokens`, `total_cost`.
- `operation-stats` row: `operation_id`, `service_operation_name`,
  `service_name`, `model_info`, `total`, `success`, `failed`, `bytes`,
  `took`, `free`, `paid`, `daily_stats[]` (each `date`, `date_as_string`,
  stats), `code_stats`, `model_info`, `vendor_info`, `region_info`.
- Log item keys include `trace_id`, `token`, `model_info.name`,
  `service_operation_name`, `code`, `status`, `duration`, `ttft_ms`, `bytes`,
  `prompt_tokens` (API spelling), `completion_tokens`, `price`,
  `discount_factor`, `request`, `timestamp`. There is no single-log endpoint;
  the detail is in the list row. Status filter over the wire is `1`=success,
  `0`=failed (the UI labels row 2 as 失败, but stored failed rows are 0;
  status=2 returns 0 rows). The `creator` query param returns HTTP 403 for
  this account, so the CLI filters `creator` client-side from `account` /
  `creator_info`. `member` on usage similarly returns 403; pass it at your own
  risk. Log date params `from_date`/`to_date` are inclusive `YYYY-MM-DD`.
- Order item fields: `id`, `ident`, `service`, `service_type`,
  `service_obj_id`, `quantity`, `amount`, `price`, `balance`, `payment`,
  `status`, `type` (`NEW`/`SETTLE`), `vendor`, `created_at`, `paid_at`,
  `props` (`name`, `region`, `vendor`, `gpu_num`, `image_id`, `sale_mode`,
  `image_info`, `product_id`, `unit_price`, `billing_type`, `machine_info`,
  `stock_locked`, `instance_ident`, `purchase_quantity`). Status labels:
  `pending` 待支付, `paid` 已支付, `receipt` 待审核, `cancel` 已取消,
  `refunded` 已退款, `settle` 已结算, `audit_rejected` 订单关闭.
  `order?ident=` adds `price_detail` (`origin_amount`, `amount`, `price`,
  `balance`, `available_balance`, `coupon_amount`, `cash_coupon_amount`,
  `compute_coupon_amount`, `discount_coupon_amount`, `coupons`).
- Compute-market rent flow (`moark rent`): resolve product from `/market/products`
  (or `.gpus --machines`), images from `/market/images?vendor=&region=` (flatten
  the label tree; each leaf carries `image.id`), then use the same payload for
  `POST /api/pay/{ns}/order/price` and `POST /api/pay/{ns}/orders`:
  `{product_id, image_id, gpu_num, billing_type, purchase_quantity, service_type: "market"}`.
  `billing_type` is `pay_as_you_go` (default, `purchase_quantity` fixed to 1,
  upfront `price` = 0 and bills hourly from compute coupons/balance),
  `daily`, `weekly`, or `monthly` (unit price from `day_price`/`week_price`/
  `month_price`; `purchase_quantity` = number of days/weeks/months). The UI
  forces `gpu_num=1` for `virtual_gpu` products and caps it at `gpu_idle`.
  A zero-upfront order is returned `paid` immediately and provisions an instance
  asynchronously (order detail `props.instance_ident` / `resource`); a prepaid
  order with `price > 0` returns `pending` and must be paid via the dashboard
  URL `https://moark.com/{ns}/dashboard/billing/orders/{ident}/pay` (3rd-party
  alipay/wepay/stripe through `POST /{ns}/order?ident=&type=`). `moark rent`
  prints that URL; `--wait` polls the instance list for the paid order.
- Pay-api endpoints also exist but are not wired into the CLI yet:
  `/consumption` detail + `/consumption/summary` (`[{service_type, amount}]`),
  `/invoice` (currently empty for this account), and `orderCancel`/`orderSelectPay`.

Instance JSON fields: `id` (numeric id used in action URLs), `ident` (human
string), `status`, `gpu_model`, `gpu_num`, `gpu_idle`, `vram`, `cpu_num`,
`ram`, `system_disk`, `data_disk`, `billing_type`, `runtime`, `created_at`,
`started_at`, `stopped_at`, `expired_at`, `machine_expired_at`,
`machine_ident`, `machine_unavailable`, `product_id`, `image_id`, and
`ssh_props` with `vm_id`, `ssh_host`, `ssh_port`, `ssh_user`,
`jupyter_host`, `jupyter_port`, `jupyter_token`.

Statuses seen: `running`, `stopped`, `pending`, `restarting`, `failed`.
`stopped_at` (ms) anchors the shutdown retention window: the dashboard resets
it on shutdown (`reset-shutdown`), keeps the instance's disks for ~36h, then
auto-releases it. `moark stop` (`shutdown`) is the non-destructive power-off;
`moark rm` (`destroy`) wipes disks permanently. `moark show` prints the
`retained` estimate for stopped instances.
`gpu_idle < gpu_num` means starting with GPUs may fail; start CPU-only instead.

`/market/products` powers `moark gpus`: each item is a machine (`product_id`,
`machine_ident`, `region`, `vendor`, `gpu_model`, `gpu_num`, `gpu_idle`,
`hour_price`, `health_status`, `expired_at`, `unavailable_for_start`, ...).
A machine is shown as available when `gpu_idle > 0`, `health_status != 0` and
`expired_at` is in the future (same rule as the dashboard card dimming).
`unavailable_for_start` is `true` on all products and does not mean the
instance cannot be created; ignore it for availability.

Port publishing range is 1025–29999; it requires a `running` instance and
`enable_port` on the instance.

## Model hub, datasets, fine-tuning and API pipelines

All paths are under `/api/base` unless noted. List envelopes are `{total, items}`
for account endpoints and `{total, models}` / `{total, datasets}` for the public
marketplace (`GET /models`, `GET /datasets`).

| Method + path | Purpose |
|---|---|
| GET `/models` | public model market (`page, size, sort_field, keywords, type, library, language, license, tag_slug`) |
| GET `/datasets` | public dataset market (`page, size, sort_field, keywords, license, language, tag_slug`) |
| GET `/{ns}/models` | account models (`page, size, sort_field, type`) |
| GET `/{ns}/datasets` | account datasets (`page, size, sort_field`) |
| GET `/{ns}/model/{name}` | public model detail (+ `tags`, `parent`, `href`) |
| GET `/{ns}/dataset/{name}` | public dataset detail |
| GET/POST `/{ns}/model/{name}/tags` | read / set model tags (POST body = array of tag ids) |
| GET/POST `/{ns}/dataset/{name}/tags` | read / set dataset tags (POST body = array) |
| GET `/{ns}/model/{name}/datasets\|apps\|evaluation[/support]` | model relations/eval |
| GET `/{ns}/dataset/{name}/models\|apps\|evaluation[/support]` | dataset relations/eval |
| POST `/{ns}/models` | create model (`project/title/license/visible/model_type`, lora adds `parent_model_path`, `lfs`) |
| PATCH `/{ns}/models` | update model (body = full record incl. `id`) |
| DELETE `/{ns}/models?id=<id>` | delete model |
| POST `/{ns}/datasets` | create dataset (body = full record; see caveat below) |
| PATCH `/{ns}/datasets` | update dataset (body = full record incl. `id`) |
| DELETE `/{ns}/datasets?id=<id>` | delete dataset |
| GET `/{ns}/training` | training tasks (`page, size, creator`) |
| POST `/{ns}/training` | create task (`name, type, compute_id`) |
| GET/POST/DELETE `/{ns}/training/{id}` | show / update / delete a task |
| GET `/{ns}/training/{id}/token` | storage token (`ak, sk, session_token, endpoint, bucket, prefix, path`) |
| POST `/{ns}/training/{id}/log` | body `{tail}` (fresh tasks may 400) |
| POST `/{ns}/training/{id}/update-status` | body `{status}` |
| GET/POST `/{ns}/training/{id}/image` | list / upload images (`page, size`) |
| GET/POST `/{ns}/training/{id}/image/{imgid}` | image detail / update caption |
| POST `.../image/append-captions`, `.../image/process` | image dataset bulk ops |
| GET `.../image/process-result` | `{status, message, processed_count, result}` |
| GET/POST/DELETE `/{ns}/training/{id}/text` | list / add / delete text files |
| POST `.../text/process`, GET `.../text/process-result` | text dataset process |
| GET `/{ns}/training/{id}/checkpoint` | checkpoints list |
| POST `.../checkpoint/{cp}/save`, `.../save-with-model` | save checkpoint (`project,title,visible,license`; with-model adds `model_type:"lora"`, `parent_model_path:"hf-models/<base last segment>"`) |
| POST `.../third-party/swanlab-result` | swanlab result callback |
| GET/POST `/{ns}/workflows` | list (`page, size, creator`) / create (`name, description`) |
| PUT/DELETE `/{ns}/workflows/{ident}` | update (must include `name`) / delete |
| GET/POST `.../draft` | read / save draft (`{edges,nodes}`) |
| GET/POST `.../publish` | published record (400 before publish) / publish |
| GET `.../historys`, `.../logs`, `.../logs/{logid}` | versions / run logs |
| GET `.../node-executions/{nodeid}` | node execution record (400 if unknown) |
| DELETE `.../versions/{ver}` | delete a version |
| GET `/workflows/demo` | built-in demo workflows (plain array) |
| GET `/workflows/param-templates` | requires `path, operation_id, model`; plain array |
| GET `/workflows/param-templates/{id}` | one param template |

Public market sort values: `hot`, `downloads`, `likes`, `updatedAt` (other
values return 400 listing allowed values). Model `type` is `base` or `lora`
(`all` is normalized to `base` or omitted). Public detail endpoints use the
**name**, not the numeric id; keyword search uses `keywords` (global search is
`/search?q=`). `dataset` and `task` filters on the marketplace are ignored by
the server.

Model/dataset mutation caveats: the dashboard's dataset form calls a frontend
`/api/datasets` route (401/400 "新建数据集表单校验失败"), while account-scoped
`POST /{ns}/datasets` with the full record returned `null` and left no item;
`POST /{ns}/models` on this account fails "can't get Gitee AccessToken".
`PATCH` with a full record and `DELETE?id=` do respond, and tag `POST` bodies
must be arrays (not objects). Treat create/update as best-effort and verify
with `list`.

Training/dataset constraints: task statuses `PREPARING, PAY_PENDING, QUEUED,
ENV_PREPARE, ENV_PREPARE_ERROR, TRAINING, PAUSED, DONE, ERROR, STOOPED`;
processing sub-statuses `INITIALIZED, NOT_START, QUEUED, DATA_ERROR, PROCESING,
ERROR, DONE`; types `z_image_lora(_dreambooth), flux_lora(_dreambooth),
sdxl_lora(_dreambooth), qwen_image_lora(_dreambooth), lmm_sft, llm_grpo`.
Task update sends `{base_model_path, type, params: JSON string}`; the server
persists `params`. Image/text upload bodies come from the dashboard's upload
flow; pass raw JSON with `--body-json`/`--body-file`.

Workflow caveats: the URL/API spelling is `workflow`, `draft`, `historys`.
Single workflow GET is 405, so `show` reads the list item and `/draft`. `PATCH
/{ns}/workflows/{ident}` is 405; use `PUT` with `name`. `POST /workflows` returns
`{id, ident, ..., current_version_id: 0}`. Draft nodes include `start`, `end`,
`model`; model nodes have `operation_id`, `operation_path`, `model.name`.

## Organization, teams and members

All organization endpoints live under an organization namespace
(`account_type: 2`) such as `/exampleorg`; personal namespaces
(`account_type: 1`, e.g. `/exampleuser`) return HTTP 403 `无操作权限`.
`GET /namespaces` lists namespaces (`path`, `name`, `account_type`, `status`).
`moark_orgapi.resolve_org_namespace` picks an explicit `--namespace`, env
`MOARK_ORG_NAMESPACE`, config `org_namespace`/`org_namespace_path`, an org
config `namespace`, or the only enabled org; personal namespaces are rejected
locally with a hint. Other flags: `--page` (1), `--perpage` (20), `--keyword`.

| Method + path | Purpose / body |
|---|---|
| GET `/namespaces` | namespaces (`account_type` 1 personal, 2 organization) |
| GET/PUT/DELETE `/{ns}/organizations` | org info / update `{name,details,homepage,gitee_org_id?}` / dissolve `?code=` |
| POST `/{ns}/org/verify-code` | body `{scene}`: `QUIT_ORG`, `TRANSFER_ORG`, `DISSOLVE_ORG` |
| PUT `/{ns}/org/owner` | body `{user_id,code}` (owner transfer after verify) |
| GET/PUT `/{ns}/org/quota` | body `{member_quota_enabled,member_quota_apply_enabled,member_monthly_quota}` |
| GET/PUT `/{ns}/org/member-default-config` | body `{member_model_limit_mode,service_ids?,member_monthly_quota?}` |
| GET/PUT `/{ns}/org/model-config` | body `{model_limit_mode:"all"|"custom",service_ids?}` |
| GET `/{ns}/org/model-config/services` | service list for model-limit pickers |
| GET `/{ns}/member/quota` | your own quota under the org (`teams`, `can_apply`, ...) |
| GET `/{ns}/org/members/list` | query `{page,size,keyword,role,team_id,user_id,status}` |
| GET `/{ns}/org/members/statistics` | member stats (spelling `statistics`) |
| GET `/{ns}/org/members/{uid}` | member detail + `quota` |
| PUT `/{ns}/org/members/{uid}` | body `{role}` (`owner`/`admin`/`member`) |
| PUT `/{ns}/org/members/status/{uid}` | query `{status:"enable"|"disable"}` |
| PUT `/{ns}/org/members/{uid}/remark-name` | body `{remark_name}` |
| PUT `/{ns}/org/members/quota` | body `{user_ids:[...],base_quota_source:"organization"}` or `{...,"personal",personal_base_quota:N}` |
| DELETE `/{ns}/org/members/{uid}` | remove member from organization |
| GET `/POST` `/{ns}/org/teams` | list `{page,size,keyword}` / create `{name,leader_user_id?,members:[{user_id}]}` |
| PUT `/{ns}/org/teams/{id}` | replace body `{name,leader_user_id?,members:[{user_id}]}` |
| PUT `/{ns}/org/teams/{id}/quota` | body `{member_monthly_quota:N| -1}` (-1 = inherit org) |
| PUT/DELETE `/{ns}/org/teams/{id}/members/{uid}` | add/remove team member |
| PUT `/{ns}/org/teams/{id}/leader/{uid}` | set team leader |
| DELETE `/{ns}/org/teams/{id}/leader` | clear team leader |
| GET/PUT `/{ns}/org/teams/{id}/model-config` | body `{model_limit_mode:"organization"|"custom",service_ids?}` |
| GET `/{ns}/members/invite/link?role=member` | invite token `{invite}`; link `{origin}/organizations/{ns}/invite/{token}` |
| GET `/{ns}/invite/apply/list` | invite applications (`status`: `PENDING`/`APPROVED`/`REJECTED`) |

Team update (`PUT /org/teams/{id}`) replaces `members` and `leader`; the CLI
therefore fetches the current team members (`/org/members/list?team_id=`)
when `--members` is omitted and sends them back, and only sends
`leader_user_id` when `--leader` is given. There is no team-delete endpoint
(the dashboard exposes none either), so `create` leaves irreversible state
unless the team is emptied/renamed. Member quota values are non-negative
integers; team quota accepts `-1`/`organization` as inherit. Model-limit mode
is `all|custom` at org level and `organization|custom` for teams/member
default; `custom` requires non-empty `service_ids`.

Live response shapes: team `{id,name,leader,member_count,
available_model_count,model_limit_mode}`; member `{organization_id,role,
status,user_id,amount,created_at,nickname,username,user_image,mobile,email,
deleted,quota:{period_month,limited,base_quota_source,
organization_base_quota,personal_base_quota,base_quota,temporary_quota,
total_quota,balance_used,coupon_used,resource_package_used,
subscription_used,credit_used,used_quota,remaining_quota}}`; org
`{id,name,path,details,audit_count,member_quota_enabled,
member_quota_apply_enabled,member_monthly_quota}`; org quota adds
`member_quota_previous_month_usage:{period_month,maximum_usage,
average_usage}`. For this account `exampleorg` is org id 200001 with owner
member 100001; `moark teems` defaults to it.

## Jupyter

- URL: `http://<jupyter_host>:<jupyter_port>/<vm_id>/lab?token=<token>`
  (`vm_id` already starts with `vm-`). The API token endpoint returns plain
  text; the dashboard appends `?token=` to the link.
- Standard Jupyter Server REST endpoints work under that base: `/api/status`,
  `/api/contents`, `/api/sessions`, `/api/kernels`, `/api/terminals`.
- Auth failure is 403; no credentials redirects to `/login`.
- Kernels opened through the REST API start with cwd `/data`, which is also
  the Jupyter contents root: `/api/contents/foo.txt` maps to `/data/foo.txt`.
  The CLI maps absolute paths automatically (`ls /data` lists the root via REST,
  paths outside the root such as `/etc` go through a kernel). Only `/data` and
  `/root` survive image changes; destruction wipes all.

## SSH password and tunnels

- SSH requires a password set through
  `PATCH /market/{ns}/instances/{id}/password` (hashed server-side). The
  dashboard enforces a policy mirrored in `moark_ssh.password_problems`:
  12–32 chars, must contain upper + lower + digit and at least 3 of the 4
  classes (upper/lower/digit/symbol), no triple repeated chars, no 4-char
  ascending/descending run (letters or digits), no qwerty row fragments, no
  repeated substring pattern.
- `moark passwd <ident>` generates a 20-char compliant password with `secrets`,
  PATCHes it, and saves it under `ssh_passwords.<ident>` in the CLI config
  (0600). `moark ssh` / `moark tunnel` call the same provisioning path when no
  password is stored, so the first SSH connection works without prompting.
  Generated passwords are alphanumeric (upper+lower+digit = 3 classes): symbols
  are allowed by the API policy but were observed to pass PATCH and then fail
  the container's SSH login, so generation avoids them. The new password also
  works immediately (no restart needed).
- SSH endpoint comes from `ssh_props`: `ssh_user@ssh_host -p ssh_port` (the
  user already includes `+vm-...`). Password auth is fed to OpenSSH through
  `SSHPASS` + `sshpass -e`; a key can be used with `--identity`.
- Tunnels are `ssh -N -L <spec>` processes. Background ones record pid, forwards
  and log in `~/.local/state/moark/tunnels.json`; manage with `moark tunnels`
  and `moark tunnels kill <ident|pid|all>`.

## GPU inspection

| Hardware | Command |
|---|---|
| NVIDIA | `nvidia-smi` |
| Moore Threads / MetaX 沐曦 | `mx-smi` (may print as `ht-smi`) |
| Ascend | `npu-smi info` |
| Enflame 燧原 | `ef-smi` |

Never assume NVIDIA.

## Workflows

Prefer SSH for in-instance commands and transfers; it avoids the per-command
Jupyter kernel session and streams output. Use `jlab`/`exec` only as a fallback
(no `sshpass`/key, no cookie for password provisioning, or needing Jupyter's
kernel/job/JSON APIs).

**Training:** copy the script over SSH (`scp`/`rsync` using the printed
`ssh_props` endpoint and saved password), then
`moark ssh <id> -- 'python /data/train.py'`. Long jobs:
`moark ssh <id> -- 'nohup python /data/train.py > /data/train.log 2>&1 &'`,
then `moark ssh <id> -- 'tail -n 50 /data/train.log'`. Fallback:
`moark jlab <id> put ./train.py /data/train.py` +
`moark jlab <id> sh '...'`.

**Model server:** start vLLM with nohup, poll the log, then expose it with
`moark tunnel <id> --port 8188 -b` (or publish port 8188 when enabled).
`moark tunnel` auto-provisions the SSH password if needed; check the log path
printed on start, and stop it with `moark tunnels kill <id>`.

**Files:** prefer `scp`/`sftp`/`rsync` over SSH; for the `jlab` fallback,
text/binary are detected automatically and `put` creates remote parent
directories while `get` creates local ones (whole-file JSON/base64, slower for
large files).

## Standalone jlab.py

```bash
export JLAB_URL="http://<host>:<port>/vm-<id>"   # base, NO /lab
export JLAB_TOKEN="<token>"
python3 "$J" doctor | status | ls [path] | run <code> | sh <cmd>
python3 "$J" put <local> <remote> | get <remote> <local>
python3 "$J" kernels | clean
```

Prepend `--json` to `status`, `ls`, `kernels`, `run`. Env: `JLAB_TIMEOUT`
(default 600s). Exit codes: 0 ok, 1 usage/config, 2 auth/HTTP, 3 remote error.
Each execution creates a session and deletes it in `finally`.

Offline tests: `python3 -m unittest discover -s <skill>/tests -v`
