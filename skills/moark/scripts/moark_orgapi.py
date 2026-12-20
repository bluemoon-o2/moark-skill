"""Shared organization, member and team lookups for the moark CLI."""
import os
import urllib.parse

from moark_api import MoarkError, fail
from moark_util import disp_width, pad


# -------------------------------------------------------------- namespaces ----
def fetch_namespaces(client):
    data = client.request("GET", "/namespaces")
    if isinstance(data, dict):
        data = data.get("items") or data.get("namespaces") or []
    return data if isinstance(data, list) else []


def org_entries(namespaces):
    out = []
    for entry in namespaces or []:
        if not isinstance(entry, dict):
            continue
        try:
            kind = int(entry.get("account_type") or 0)
        except (TypeError, ValueError):
            kind = 0
        if kind == 2:
            out.append(entry)
    return out


def enabled_orgs(namespaces):
    return [
        entry for entry in org_entries(namespaces)
        if str(entry.get("status") or "enable") not in ("disable", "disabled")
    ]


def resolve_org_namespace(client, args, cfg):
    """Find the organization namespace (account_type 2) for org commands."""
    explicit = getattr(args, "namespace", None) or os.environ.get("MOARK_ORG_NAMESPACE")
    cfg = cfg or {}
    try:
        namespaces = fetch_namespaces(client)
    except MoarkError:
        namespaces = []
    orgs = enabled_orgs(namespaces)
    org_paths = [str(entry.get("path")) for entry in orgs]
    kinds = {}
    for entry in namespaces or []:
        if isinstance(entry, dict):
            try:
                kinds[str(entry.get("path"))] = int(entry.get("account_type") or 0)
            except (TypeError, ValueError):
                kinds[str(entry.get("path"))] = 0
    if explicit:
        if kinds.get(explicit) == 1:
            hint = f" (use: {', '.join(org_paths)})" if org_paths else ""
            fail(
                f"namespace '{explicit}' is a personal namespace (account_type 1); "
                f"organization commands need an organization namespace{hint}",
                1,
            )
        return explicit
    configured = cfg.get("org_namespace") or cfg.get("org_namespace_path")
    if configured and (not namespaces or str(configured) in kinds):
        return str(configured)
    if cfg.get("namespace") and str(cfg.get("namespace")) in org_paths:
        return str(cfg.get("namespace"))
    if len(orgs) == 1:
        return str(orgs[0].get("path"))
    if not orgs:
        fail(
            "no organization namespace found; create or join an organization, "
            "or pass --namespace <org> (see `moark teems orgs`)",
            1,
        )
    fail(
        "multiple organization namespaces; pass --namespace <org>: "
        + ", ".join(org_paths),
        1,
    )
    return ""


def origin_of(base):
    text = str(base or "https://moark.com")
    try:
        parts = urllib.parse.urlsplit(text)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    except (TypeError, ValueError):
        pass
    if "://" in text:
        schem, rest = text.split("://", 1)
        return schem + "://" + rest.split("/")[0]
    return "https://moark.com"


# ------------------------------------------------------------------ lists ----
def flatten_refs(raw):
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        source = list(raw)
    else:
        source = [raw]
    out = []
    for item in source:
        for part in str(item).split(","):
            text = part.strip()
            if text and text not in out:
                out.append(text)
    return out


def parse_int_list(raw, label="id"):
    parts = flatten_refs(raw)
    out = []
    for part in parts:
        try:
            num = int(part)
        except (TypeError, ValueError):
            fail(f"invalid {label} '{part}' (expected integer)", 1)
        if num not in out:
            out.append(num)
    return out


def parse_amount(raw, label="amount"):
    text = str(raw).strip()
    try:
        num = float(text)
    except (TypeError, ValueError):
        fail(f"invalid {label}: {raw}", 1)
    if num < 0:
        fail(f"{label} cannot be negative", 1)
    return int(num) if num == int(num) else num


def parse_integer(raw, label="amount"):
    num = parse_amount(raw, label)
    if num != int(num):
        fail(f"{label} must be an integer: {raw}", 1)
    return int(num)


# ---------------------------------------------------------------- members ----
def fetch_members(client, ns, query=None):
    data = client.request("GET", f"/{ns}/org/members/list", query=query)
    if isinstance(data, dict):
        items = data.get("items") or data.get("data") or []
        total = data.get("total")
        if total is None:
            total = len(items)
        return items, total
    items = data or []
    return items, len(items)


def fetch_all_members(client, ns, filters=None):
    query = {"page": 1, "size": 100}
    if filters:
        for key, value in filters.items():
            if value is not None:
                query[key] = value
    items = []
    total = None
    page = 1
    while page <= 100:
        query["page"] = page
        batch, count = fetch_members(client, ns, query)
        if total is None:
            total = count
        if not batch:
            break
        items += batch
        if len(items) >= int(total or 0):
            break
        page += 1
    return items


def member_label(member):
    return str(
        member.get("remark_name")
        or member.get("nickname")
        or member.get("username")
        or member.get("user_id")
        or "-"
    )


def resolve_member(client, ns, ref, members=None):
    text = str(ref).strip()
    if not text:
        fail("member reference cannot be empty", 1)
    pool = members if members is not None else fetch_all_members(client, ns)
    if text.isdigit():
        for member in pool:
            if str(member.get("user_id")) == text:
                return member
        try:
            detail = client.request("GET", f"/{ns}/org/members/{int(text)}")
        except MoarkError:
            detail = None
        if isinstance(detail, dict) and detail:
            return detail
        fail(f"member not found: {ref}", 1)
    exact = [
        m for m in pool
        if str(m.get("username")) == text
        or str(m.get("nickname")) == text
        or str(m.get("remark_name")) == text
    ]
    lower = text.lower()
    matches = exact or [
        m for m in pool
        if lower in member_label(m).lower()
        or lower in str(m.get("username") or "").lower()
    ]
    if not matches:
        fail(f"member not found: {ref}", 1)
    if len(matches) > 1:
        labels = ", ".join(
            f"{m.get('user_id')}:{member_label(m)}" for m in matches
        )
        fail(f"ambiguous member '{ref}': {labels}", 1)
    return matches[0]


def resolve_member_id(client, ns, ref, members=None):
    member = resolve_member(client, ns, ref, members)
    uid = member.get("user_id")
    if uid is None:
        fail(f"member has no user_id: {ref}", 1)
    return int(uid)


# ------------------------------------------------------------------ teams ----
def fetch_teams(client, ns, query=None):
    data = client.request("GET", f"/{ns}/org/teams", query=query)
    if isinstance(data, dict):
        items = data.get("items") or data.get("data") or []
        total = data.get("total")
        if total is None:
            total = len(items)
        return items, total
    items = data or []
    return items, len(items)


def fetch_all_teams(client, ns):
    query = {"page": 1, "size": 100}
    items = []
    total = None
    page = 1
    while page <= 100:
        query["page"] = page
        batch, count = fetch_teams(client, ns, query)
        if total is None:
            total = count
        if not batch:
            break
        items += batch
        if len(items) >= int(total or 0):
            break
        page += 1
    return items


def team_label(team):
    return str(team.get("name") or team.get("id") or "-")


def resolve_team(client, ns, ref, teams=None):
    text = str(ref).strip()
    if not text:
        fail("team reference cannot be empty", 1)
    pool = teams if teams is not None else fetch_all_teams(client, ns)
    if text.isdigit():
        exact = [t for t in pool if str(t.get("id")) == text]
        if exact:
            return exact[0]
    exact = [t for t in pool if str(t.get("name")) == text]
    lower = text.lower()
    matches = exact or [
        t for t in pool if lower in str(t.get("name") or "").lower()
    ]
    if not matches:
        fail(f"team not found: {ref}", 1)
    if len(matches) > 1:
        labels = ", ".join(
            f"{t.get('id')}:{team_label(t)}" for t in matches
        )
        fail(f"ambiguous team '{ref}': {labels}", 1)
    return matches[0]


# ---------------------------------------------------------------- display ----
def render_pairs(pairs):
    pairs = [(label, value) for label, value in pairs if value not in (None, "")]
    if not pairs:
        return
    width = max(disp_width(label) for label, _ in pairs)
    for label, value in pairs:
        print(f"{pad(label, width)}  {value}")


def yes_no(value):
    if value is None:
        return "-"
    return "yes" if value else "no"
