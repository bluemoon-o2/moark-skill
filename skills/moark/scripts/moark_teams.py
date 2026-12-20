"""Organization, team and member management for the moark dashboard.

All endpoints here live under an organization namespace (account_type 2),
for example /exampleorg/org/teams. Using a personal namespace returns HTTP
403 无操作权限. `moark teems orgs` lists the accessible namespaces.

Other modules: moark_teams_data (payload builders), moark_teams_http
(endpoint calls), moark_teams_render (tables/pairs), moark_team_members
(member actions) and moark_team_settings (quota/config/invite actions).
"""
import json

from moark_api import MoarkError, build_client, fail
from moark_orgapi import (
    enabled_orgs,
    fetch_all_members,
    fetch_namespaces,
    fetch_teams,
    resolve_member_id,
    resolve_org_namespace,
    resolve_team,
    team_label,
)
from moark_team_members import run_members_action
from moark_team_settings import run_settings_action
from moark_teams_data import _member_ids_from_refs, _refs, build_team_body, build_teams_query
from moark_teams_http import post_team, put_team
from moark_teams_render import render_namespaces, render_team, render_teams

BASIC_ACTIONS = ("list", "show", "create", "update")
MAMBERS_ACTIONS = (
    "members", "member", "add-member", "remove-member", "kick-member",
    "leader", "clear-leader", "role", "status", "remark",
)
SETTINGS_ACTIONS = (
    "quota", "member-quota", "team-quota", "invite", "applies", "settings",
    "model-config", "member-default-config", "team-model-config",
    "verify-code", "transfer-owner", "dissolve",
)


def _run_basic(action, args, client, ns, refs, json_out):
    plain_refs = [r for r in refs if r.lower() != "set"]
    if action == "list":
        keyword = getattr(args, "keyword", None) or (" ".join(refs) if refs else None)
        query = build_teams_query(args)
        if keyword:
            query["keyword"] = keyword
        items, total = fetch_teams(client, ns, query)
        if json_out:
            print(json.dumps({"total": total, "items": items},
                             ensure_ascii=False, indent=2))
            return
        if not items:
            print("no teams")
            return
        render_teams(items)
        print(f"\ntotal: {total}")
        return

    if action == "show":
        if len(refs) != 1:
            fail("usage: moark teems show <team>", 1)
        team = resolve_team(client, ns, refs[0])
        if json_out:
            print(json.dumps(team, ensure_ascii=False, indent=2))
        else:
            render_team(team)
        return

    if action == "create":
        name = getattr(args, "name", None) or (" ".join(refs) if refs else "")
        leader_id = None
        if getattr(args, "leader", None):
            leader_id = resolve_member_id(client, ns, getattr(args, "leader"))
        member_ids = _member_ids_from_refs(client, ns, getattr(args, "members", None))
        body = build_team_body(name, leader_id=leader_id, member_ids=member_ids)
        data = post_team(client, ns, body)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        team = data if isinstance(data, dict) else {}
        print(f"created team {team_label(team)}"
              f"#{team.get('id') if team.get('id') is not None else '?'}")
        return

    if action == "update":
        if not plain_refs:
            fail("usage: moark teems update <team> [new-name] [--leader M] "
                 "[--members A,B]", 1)
        team = resolve_team(client, ns, plain_refs[0])
        team_id = team.get("id")
        name = getattr(args, "name", None) or (
            " ".join(plain_refs[1:]) if len(plain_refs) > 1 else team.get("name")
        )
        leader_id = None
        leader_arg = getattr(args, "leader", None)
        if leader_arg:
            leader_id = resolve_member_id(client, ns, leader_arg)
        members_arg = getattr(args, "members", None)
        if members_arg is not None:
            member_ids = _member_ids_from_refs(client, ns, members_arg)
        else:
            existing = fetch_all_members(client, ns, {"team_id": team_id})
            member_ids = [
                int(m.get("user_id")) for m in existing
                if m.get("user_id") is not None
            ]
        if (not name or name == team.get("name")) and leader_id is None \
                and members_arg is None and not getattr(args, "name", None):
            fail("update: nothing to change (give a new name, --leader or --members)", 1)
        body = build_team_body(name, leader_id=leader_id, member_ids=member_ids)
        data = put_team(client, ns, team_id, body)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"updated team {team_label(team)}#{team_id}")
        return



def cmd_teems(args):
    client, cfg, _source = build_client(args)
    action = (getattr(args, "teems_cmd", None) or "list").lower()
    if action == "ls":
        action = "list"
    if action == "orgs":
        names = fetch_namespaces(client)
        if getattr(args, "json", False):
            print(json.dumps(names, ensure_ascii=False, indent=2))
            return
        if not names:
            print("no namespaces")
            return
        render_namespaces(names)
        orgs = enabled_orgs(names)
        if orgs:
            print("\norganization namespaces: " +
                  ", ".join(str(entry.get("path")) for entry in orgs))
        return
    ns = resolve_org_namespace(client, args, cfg)
    refs = _refs(args)
    json_out = bool(getattr(args, "json", False))
    try:
        if action in BASIC_ACTIONS:
            _run_basic(action, args, client, ns, refs, json_out)
        elif action in MAMBERS_ACTIONS:
            run_members_action(action, args, client, ns, refs, json_out)
        elif action in SETTINGS_ACTIONS:
            run_settings_action(action, args, client, ns, refs, json_out)
        else:
            fail(f"unknown teems action: {action}", 1)
    except MoarkError as exc:
        message = str(exc)
        if "HTTP 403" in message:
            try:
                orgs = enabled_orgs(fetch_namespaces(client))
                if orgs:
                    paths = ", ".join(str(entry.get("path")) for entry in orgs)
                    message += (f"\n  organization namespaces available: {paths}; "
                                "pass --namespace <path>")
            except MoarkError:
                pass
        fail(message, exc.code)
