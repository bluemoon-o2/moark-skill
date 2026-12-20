"""Terminal renderers for organization, team and member data."""
from moark_orgapi import member_label, render_pairs, team_label, yes_no
from moark_util import fit, pad
# --------------------------------------------------------------- display ---
def _num_text(value):
    if value is None:
        return "-"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(num)) if num == int(num) else str(num)


def _table(columns, rows):
    print("  ".join(pad(name, width, right) for name, width, right in columns).rstrip())
    for row in rows:
        print("  ".join(
            pad(value, width, right)
            for value, (_, width, right) in zip(row, columns)
        ).rstrip())


def render_namespaces(entries):
    columns = [
        ("PATH", 18, False), ("NAME", 20, False),
        ("TYPE", 14, False), ("STATUS", 9, False),
    ]
    rows = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        try:
            kind = int(entry.get("account_type") or 0)
        except (TypeError, ValueError):
            kind = 0
        kind_text = {1: "personal", 2: "organization"}.get(kind, str(kind))
        rows.append([
            fit(str(entry.get("path") or "-"), 18),
            fit(str(entry.get("name") or "-"), 20),
            kind_text,
            str(entry.get("status") or "-"),
        ])
    _table(columns, rows)


def _leader_text(leader):
    if isinstance(leader, dict):
        label = member_label(leader)
        uid = leader.get("user_id")
        return f"{label} ({uid})" if uid not in (None, "") else label
    if leader in (None, ""):
        return "-"
    return str(leader)


def render_teams(items):
    columns = [
        ("ID", 8, True), ("NAME", 24, False), ("LEADER", 22, False),
        ("MEMBERS", 8, True), ("MODELS", 7, True), ("MODEL-LIMIT", 14, False),
    ]
    rows = []
    for team in items:
        rows.append([
            str(team.get("id") or "-"),
            fit(team_label(team), 24),
            fit(_leader_text(team.get("leader")), 22),
            _num_text(team.get("member_count")),
            _num_text(team.get("available_model_count")),
            str(team.get("model_limit_mode") or "-"),
        ])
    _table(columns, rows)


def render_team(team, config=None):
    pairs = [
        ("id", team.get("id")),
        ("name", team.get("name")),
        ("leader", _leader_text(team.get("leader"))),
        ("member_count", team.get("member_count")),
        ("available_model_count", team.get("available_model_count")),
        ("model_limit_mode", team.get("model_limit_mode")),
    ]
    if team.get("member_monthly_quota") is not None:
        pairs.append(("member_monthly_quota", team.get("member_monthly_quota")))
    if config:
        pairs.append(("team_model_limit_mode", config.get("model_limit_mode")))
        pairs.append(("team_service_ids", ", ".join(str(x) for x in config.get("service_ids") or []) or "-"))
    render_pairs(pairs)


def _quota_text(member):
    quota = member.get("quota")
    if not isinstance(quota, dict) or not quota:
        return "-"
    remaining = _num_text(quota.get("remaining_quota"))
    total = _num_text(quota.get("total_quota"))
    return f"{remaining}/{total}"


def _member_teams(member):
    for key in ("teams", "teams_info"):
        value = member.get(key)
        if isinstance(value, list) and value:
            names = []
            for team in value:
                if isinstance(team, dict):
                    names.append(str(team.get("name") or team.get("id") or "-"))
                else:
                    names.append(str(team))
            return ", ".join(names)
    value = member.get("team_id")
    if value not in (None, "", 0):
        return str(value)
    return "-"


def render_members(items):
    columns = [
        ("UID", 8, True), ("USERNAME", 16, False), ("REMARK", 16, False),
        ("ROLE", 7, False), ("STATUS", 8, False), ("TEAMS", 14, False),
        ("QUOTA LEFT/TOTAL", 16, True),
    ]
    rows = []
    for member in items:
        rows.append([
            str(member.get("user_id") or "-"),
            fit(str(member.get("username") or "-"), 16),
            fit(str(member.get("remark_name") or member.get("nickname") or "-"), 16),
            str(member.get("role") or "-"),
            str(member.get("status") or "-"),
            fit(_member_teams(member), 14),
            _quota_text(member),
        ])
    _table(columns, rows)


def render_quota(quota):
    if not isinstance(quota, dict) or not quota:
        print("(no quota data)")
        return
    pairs = [
        ("period_month", quota.get("period_month")),
        ("limited", yes_no(quota.get("limited"))),
        ("base_quota_source", quota.get("base_quota_source")),
        ("base_quota", quota.get("base_quota")),
        ("organization_base_quota", quota.get("organization_base_quota")),
        ("personal_base_quota", quota.get("personal_base_quota")),
        ("temporary_quota", quota.get("temporary_quota")),
        ("total_quota", quota.get("total_quota")),
        ("used_quota", quota.get("used_quota")),
        ("remaining_quota", quota.get("remaining_quota")),
        ("balance_used", quota.get("balance_used")),
        ("coupon_used", quota.get("coupon_used")),
        ("resource_package_used", quota.get("resource_package_used")),
        ("subscription_used", quota.get("subscription_used")),
        ("credit_used", quota.get("credit_used")),
    ]
    print_teams = quota.get("teams")
    if isinstance(print_teams, list) and print_teams:
        pairs.append(("teams", ", ".join(
            str(t.get("name") if isinstance(t, dict) else t) for t in print_teams
        )))
    if quota.get("can_apply") is not None:
        pairs.append(("can_apply", yes_no(quota.get("can_apply"))))
    render_pairs(pairs)


def render_member(member):
    pairs = [
        ("user_id", member.get("user_id")),
        ("username", member.get("username")),
        ("nickname", member.get("nickname") or member.get("nickname")),
        ("remark_name", member.get("remark_name")),
        ("role", member.get("role")),
        ("status", member.get("status")),
        ("organization_id", member.get("organization_id")),
        ("email", member.get("email")),
        ("mobile", member.get("mobile")),
        ("created_at", member.get("created_at")),
        ("deleted", yes_no(member.get("deleted"))),
        ("teams", _member_teams(member)),
    ]
    render_pairs(pairs)
    quota = member.get("quota")
    if isinstance(quota, dict) and quota:
        print("quota:")
        render_quota(quota)


def render_org_settings(info, quota=None):
    render_pairs([
        ("id", info.get("id")),
        ("name", info.get("name")),
        ("path", info.get("path")),
        ("details", info.get("details")),
        ("homepage", info.get("homepage")),
        ("audit_count", info.get("audit_count")),
        ("member_quota_enabled", yes_no(info.get("member_quota_enabled"))),
        ("member_quota_apply_enabled", yes_no(info.get("member_quota_apply_enabled"))),
        ("member_monthly_quota", info.get("member_monthly_quota")),
    ])
    if quota:
        print("")
        render_org_quota(quota)


def render_org_quota(quota):
    render_pairs([
        ("member_quota_enabled", yes_no(quota.get("member_quota_enabled"))),
        ("member_quota_apply_enabled", yes_no(quota.get("member_quota_apply_enabled"))),
        ("member_monthly_quota", quota.get("member_monthly_quota")),
    ])
    prev = quota.get("member_quota_previous_month_usage")
    if isinstance(prev, dict) and prev:
        render_pairs([
            ("previous_period", prev.get("period_month")),
            ("previous_maximum_usage", prev.get("maximum_usage")),
            ("previous_average_usage", prev.get("average_usage")),
        ])


def render_service_ids(ids):
    if not ids:
        return "-"
    return ", ".join(str(x) for x in ids)


def render_model_config(config):
    render_pairs([
        ("model_limit_mode", config.get("model_limit_mode")),
        ("service_ids", render_service_ids(config.get("service_ids"))),
    ])


def render_model_services(items):
    columns = [
        ("SERVICE_ID", 10, True), ("NAME", 34, False), ("IDENT", 28, False),
        ("OPS", 5, True),
    ]
    rows = []
    for item in items:
        ops = item.get("operations")
        ops_text = str(len(ops)) if isinstance(ops, (list, dict)) else "-"
        rows.append([
            str(item.get("service_id") or "-"),
            fit(str(item.get("name") or "-"), 34),
            fit(str(item.get("ident") or "-"), 28),
            ops_text,
        ])
    _table(columns, rows)


def render_member_default_config(config):
    render_pairs([
        ("member_model_limit_mode", config.get("member_model_limit_mode")),
        ("service_ids", render_service_ids(config.get("service_ids"))),
        ("member_monthly_quota", config.get("member_monthly_quota")),
    ])


def render_applies(items):
    columns = [
        ("ID", 8, True), ("STATUS", 10, False), ("USERNAME", 16, False),
        ("NAME", 16, False), ("REMARK", 18, False), ("CREATED", 18, False),
    ]
    rows = []
    for item in items:
        rows.append([
            str(item.get("id") or "-"),
            str(item.get("status") or "-"),
            fit(str(item.get("username") or "-"), 16),
            fit(str(item.get("name") or "-"), 16),
            fit(str(item.get("apply_remark") or item.get("remark_name") or "-"), 18),
            fit(str(item.get("created_at") or "-"), 18),
        ])
    _table(columns, rows)


