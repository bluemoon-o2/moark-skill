"""Team membership, member roles, statuses and remarks for moark teems."""
import json

from moark_api import MoarkError, fail
from moark_orgapi import (
    fetch_all_members,
    fetch_members,
    member_label,
    resolve_member,
    resolve_member_id,
    resolve_team,
    team_label,
)
from moark_teams_data import (
    _confirm_remove_member,
    build_members_query,
    normalize_member_filter_status,
    normalize_role,
)
from moark_teams_http import (
    delete_org_member,
    delete_team_leader,
    delete_team_member,
    fetch_member_stats,
    put_member_remark,
    put_member_role,
    put_member_status,
    put_team_leader,
    put_team_member,
)
from moark_teams_render import render_member, render_members


def run_members_action(action, args, client, ns, refs, json_out):
    if action == "members":
        team_id = None
        team_arg = getattr(args, "team", None)
        if team_arg:
            team = resolve_team(client, ns, team_arg)
            team_id = team.get("id")
        keyword = getattr(args, "keyword", None) or (" ".join(refs) if refs else None)
        query = build_members_query(args, team_id=team_id)
        if keyword:
            query["keyword"] = keyword
        items, total = fetch_members(client, ns, query)
        stats = {}
        if not json_out:
            try:
                stats = fetch_member_stats(client, ns, query)
            except MoarkError:
                stats = {}
        if json_out:
            print(json.dumps({"total": total, "items": items},
                             ensure_ascii=False, indent=2))
            return
        if not items:
            print("no members")
        else:
            render_members(items)
        disabled = stats.get("disabled_count") if isinstance(stats, dict) else None
        suffix = f" (disabled: {disabled})" if disabled not in (None, "") else ""
        print(f"\ntotal: {total}{suffix}")
        return

    if action == "member":
        if len(refs) != 1:
            fail("usage: moark teems member <user-id|username>", 1)
        member = resolve_member(client, ns, refs[0])
        if json_out:
            print(json.dumps(member, ensure_ascii=False, indent=2))
        else:
            render_member(member)
        return

    if action == "add-member":
        if len(refs) != 2:
            fail("usage: moark teems add-member <team> <member>", 1)
        team = resolve_team(client, ns, refs[0])
        uid = resolve_member_id(client, ns, refs[1])
        data = put_team_member(client, ns, team.get("id"), uid)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"added member {uid} to team {team_label(team)}#{team.get('id')}")
        return

    if action == "remove-member":
        if len(refs) != 2:
            fail("usage: moark teems remove-member <team> <member>", 1)
        team = resolve_team(client, ns, refs[0])
        uid = resolve_member_id(client, ns, refs[1])
        data = delete_team_member(client, ns, team.get("id"), uid)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"removed member {uid} from team {team_label(team)}#{team.get('id')}")
        return

    if action == "kick-member":
        if len(refs) != 1:
            fail("usage: moark teems kick-member <member> [-y]", 1)
        member = resolve_member(client, ns, refs[0])
        if not getattr(args, "yes", False):
            _confirm_remove_member(member, ns)
        uid = member.get("user_id")
        data = delete_org_member(client, ns, uid)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"removed member {member_label(member)} ({uid}) from {ns}")
        return

    if action == "leader":
        if len(refs) != 2:
            fail("usage: moark teems leader <team> <member>", 1)
        team = resolve_team(client, ns, refs[0])
        uid = resolve_member_id(client, ns, refs[1])
        data = put_team_leader(client, ns, team.get("id"), uid)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"set leader of team {team_label(team)}#{team.get('id')} to {uid}")
        return

    if action == "clear-leader":
        if len(refs) != 1:
            fail("usage: moark teems clear-leader <team>", 1)
        team = resolve_team(client, ns, refs[0])
        data = delete_team_leader(client, ns, team.get("id"))
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"cleared leader of team {team_label(team)}#{team.get('id')}")
        return

    if action == "role":
        if len(refs) != 2:
            fail("usage: moark teems role <member> owner|admin|member", 1)
        member = resolve_member(client, ns, refs[0])
        role = normalize_role(refs[1])
        data = put_member_role(client, ns, member.get("user_id"), role)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"set role of {member_label(member)} ({member.get('user_id')}) to {role}")
        return

    if action == "status":
        if not refs:
            fail("usage: moark teems status <member> enable|disable", 1)
        member = resolve_member(client, ns, refs[0])
        raw_status = refs[1] if len(refs) > 1 else getattr(args, "status", None)
        if not raw_status:
            fail("usage: moark teems status <member> enable|disable", 1)
        status = normalize_member_filter_status(raw_status)
        if not status:
            fail("member status must be enable or disable", 1)
        data = put_member_status(client, ns, member.get("user_id"), status)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"set status of {member_label(member)} ({member.get('user_id')}) to {status}")
        return

    if action == "remark":
        if not refs:
            fail("usage: moark teems remark <member> <remark-name>", 1)
        member = resolve_member(client, ns, refs[0])
        remark = " ".join(refs[1:])
        data = put_member_remark(client, ns, member.get("user_id"), remark)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"set remark-name of {member_label(member)} ({member.get('user_id')}) "
              f"to {remark!r}")
        return

