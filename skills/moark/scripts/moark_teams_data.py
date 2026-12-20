"""Payload builders, normalizers and shared helpers for moark teems."""
import sys

from moark_api import fail
from moark_orgapi import fetch_all_members, flatten_refs, parse_integer, parse_int_list, resolve_member_id, member_label

ROLES = ("owner", "admin", "member")
INVITE_ROLES = ("member", "admin")
SCENES = {
    "QUIT_ORG": "QUIT_ORG",
    "QUIT": "QUIT_ORG",
    "TRANSFER_ORG": "TRANSFER_ORG",
    "TRANSFER": "TRANSFER_ORG",
    "DISSOLVE_ORG": "DISSOLVE_ORG",
    "DISSOLVE": "DISSOLVE_ORG",
}
# --------------------------------------------------------------- clients ---
def _refs(args):
    raw = getattr(args, "teem_ref", None) or []
    if not isinstance(raw, (list, tuple)):
        raw = [raw]
    return [str(item) for item in raw]


def _flag_bool(args, true_name, false_name, current, label):
    t = bool(getattr(args, true_name, False))
    f = bool(getattr(args, false_name, False))
    if t and f:
        fail(f"use only one of --{true_name.replace('_', '-')} and "
             f"--{false_name.replace('_', '-')}", 1)
    if t:
        return True
    if f:
        return False
    return current


def normalize_role(raw):
    text = str(raw).strip().lower()
    if text not in ROLES:
        fail(f"unknown role '{raw}' (use owner, admin or member)", 1)
    return text


def normalize_member_filter_status(raw):
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text in ("", "none", "all"):
        return None
    if text in ("enable", "enabled", "on", "active", "1"):
        return "enable"
    if text in ("disable", "disabled", "off", "0"):
        return "disable"
    fail(f"unknown member status '{raw}' (use enable, disable or all)", 1)
    return None


def normalize_invite_role(raw):
    text = str(raw or "member").strip().lower()
    if text not in INVITE_ROLES:
        fail(f"unknown invite role '{raw}' (use member or admin)", 1)
    return text


def normalize_scene(raw):
    text = str(raw or "").strip().upper()
    if text not in SCENES:
        fail("--scene must be QUIT_ORG, TRANSFER_ORG or DISSOLVE_ORG", 1)
    return SCENES[text]


def normalize_apply_status(raw):
    text = str(raw or "all").strip().upper()
    if text in ("", "ALL"):
        return None
    if text.startswith("PEND"):
        return "PENDING"
    if text.startswith("APPR") or text.startswith("APRO"):
        return "APPROVED"
    if text.startswith("REJ"):
        return "REJECTED"
    fail(f"unknown apply status '{raw}' (use pending, approoved, rejected or all)", 1)
    return None


# -------------------------------------------------------------- payloads ---
def build_teams_query(args):
    raw_page = getattr(args, "page", None)
    page = 1 if raw_page in (None, "") else int(raw_page)
    raw_size = getattr(args, "perpage", None)
    size = 20 if raw_size in (None, "") else int(raw_size)
    if page < 1:
        fail("--page must be >= 1", 1)
    if size < 1:
        fail("--perpage must be >= 1", 1)
    query = {"page": page, "size": size}
    keyword = getattr(args, "keyword", None)
    if keyword:
        query["keyword"] = str(keyword)
    return query


def build_members_query(args, team_id=None):
    query = build_teams_query(args)
    role = getattr(args, "role", None)
    if role and str(role).lower() != "all":
        query["role"] = normalize_role(role)
    status = normalize_member_filter_status(getattr(args, "status", None))
    if status:
        query["status"] = status
    if team_id is not None:
        query["team_id"] = int(team_id)
    return query


def build_org_info_body(current, name=None, details=None, homepage=None):
    cur = current or {}
    final_name = str(
        name if name is not None else (cur.get("name") or "")
    ).strip()
    if not final_name:
        fail("organization name cannot be empty", 1)
    return {
        "name": final_name,
        "details": str(
            details if details is not None else (cur.get("details") or "")
        ),
        "homepage": str(
            homepage if homepage is not None else (cur.get("homepage") or "")
        ),
    }


def build_org_quota_body(current, enabled=None, apply_enabled=None,
                        monthly_quota=None):
    cur = current or {}
    final_enabled = (
        bool(cur.get("member_quota_enabled")) if enabled is None else bool(enabled)
    )
    final_apply = (
        bool(cur.get("member_quota_apply_enabled"))
        if apply_enabled is None else bool(apply_enabled)
    )
    if monthly_quota is None:
        final_monthly = cur.get("member_monthly_quota") or 0
    else:
        final_monthly = parse_integer(monthly_quota, "--monthly-quota")
    return {
        "member_quota_enabled": final_enabled,
        "member_quota_apply_enabled": final_apply,
        "member_monthly_quota": final_monthly,
    }


def build_team_body(name, leader_id=None, member_ids=None):
    clean = str(name or "").strip()
    if not clean:
        fail("team name cannot be empty", 1)
    body = {"name": clean}
    if leader_id is not None:
        body["leader_user_id"] = int(leader_id)
    ids = []
    for uid in member_ids or []:
        num = int(uid)
        if num not in ids:
            ids.append(num)
    body["members"] = [{"user_id": uid} for uid in ids]
    return body


def build_team_quota_body(raw):
    text = str(raw).strip().lower()
    if text in ("organization", "inherit", "inherit-organization", "-1", "org"):
        return {"member_monthly_quota": -1}
    return {"member_monthly_quota": parse_integer(raw, "--monthly-quota")}


def build_member_quota_body(user_ids, source, personal_quota=None):
    ids = []
    for uid in user_ids or []:
        num = int(uid)
        if num not in ids:
            ids.append(num)
    if not ids:
        fail("at least one member is required", 1)
    clean = str(source or "").strip().lower()
    if clean == "organization":
        return {"user_ids": ids, "base_quota_source": "organization"}
    if clean == "personal":
        if personal_quota is None:
            fail("--personal-quota is required when --base-quota-source is personal", 1)
        return {
            "user_ids": ids,
            "base_quota_source": "personal",
            "personal_base_quota": parse_integer(personal_quota, "--personal-quota"),
        }
    fail("--base-quota-source must be organization or personal", 1)
    return {}


def build_org_model_body(mode, service_ids=None):
    clean = str(mode or "").strip().lower()
    if clean not in ("all", "custom"):
        fail("--model-limit-mode for organization model-config must be all or custom", 1)
    body = {"model_limit_mode": clean}
    if clean == "custom":
        ids = parse_int_list(service_ids, "service id")
        if not ids:
            fail("--service-ids is required for custom model limit mode", 1)
        body["service_ids"] = ids
    return body


def build_team_model_body(mode, service_ids=None):
    clean = str(mode or "").strip().lower()
    if clean not in ("organization", "custom"):
        fail("--model-limit-mode for a team must be organization or custom", 1)
    body = {"model_limit_mode": clean}
    if clean == "custom":
        ids = parse_int_list(service_ids, "service id")
        if not ids:
            fail("--service-ids is required for custom model limit mode", 1)
        body["service_ids"] = ids
    return body


def build_member_default_body(mode, service_ids=None, monthly_quota=None):
    clean = str(mode or "").strip().lower()
    if clean not in ("organization", "custom"):
        fail("--model-limit-mode for member-default-config must be "
             "organization or custom", 1)
    body = {"member_model_limit_mode": clean}
    if clean == "custom":
        ids = parse_int_list(service_ids, "service id")
        if not ids:
            fail("--service-ids is required for custom model limit mode", 1)
        body["service_ids"] = ids
    if monthly_quota is not None:
        body["member_monthly_quota"] = parse_integer(
            monthly_quota, "--monthly-quota"
        )
    return body




def _member_ids_from_refs(client, ns, raw, pool=None):
    refs = flatten_refs(raw)
    if not refs:
        return []
    members = pool if pool is not None else fetch_all_members(client, ns)
    out = []
    for ref in refs:
        uid = resolve_member_id(client, ns, ref, members=members)
        if uid not in out:
            out.append(uid)
    return out


def _confirm_remove_member(member, ns):
    uid = member.get("user_id")
    if not sys.stdin.isatty():
        fail(f"refusing to remove member {uid} without --yes (stdin is not a TTY)", 1)
    print(f"Remove member {member_label(member)} ({uid}) from {ns}")
    if input("Type REMOVE to confirm: ").strip() != "REMOVE":
        fail("confirmation did not match; aborted", 1)

