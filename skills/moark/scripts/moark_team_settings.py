"""Organization settings, quota, model-config and invite actions for moark teems."""
import json
import sys

from moark_api import MoarkError, fail
from moark_orgapi import (
    fetch_all_members,
    member_label,
    origin_of,
    render_pairs,
    resolve_member,
    resolve_member_id,
    resolve_team,
    team_label,
)
from moark_teams_data import (
    _flag_bool,
    build_member_default_body,
    build_member_quota_body,
    build_org_info_body,
    build_org_model_body,
    build_org_quota_body,
    build_team_model_body,
    build_team_quota_body,
    build_teams_query,
    normalize_apply_status,
    normalize_invite_role,
    normalize_scene,
)
from moark_teams_http import (
    delete_org,
    fetch_invite_applies,
    fetch_invite_link,
    fetch_member_default_config,
    fetch_member_quota,
    fetch_model_config,
    fetch_model_services,
    fetch_org,
    fetch_org_quota,
    fetch_team_model_config,
    post_verify_code,
    put_member_default_config,
    put_member_quota,
    put_org,
    put_org_model_config,
    put_org_quota,
    put_team_model_config,
    put_team_quota,
    put_transfer_owner,
)
from moark_teams_render import (
    render_applies,
    render_member_default_config,
    render_model_config,
    render_model_services,
    render_org_quota,
    render_org_settings,
    render_quota,
    render_team,
)


def run_settings_action(action, args, client, ns, refs, json_out):
    lowered = [r.lower() for r in refs]
    is_set = "set" in lowered
    plain_refs = [r for r in refs if r.lower() != "set"]
    if action == "quota":
        current = fetch_org_quota(client, ns)
        if not is_set:
            if json_out:
                print(json.dumps(current, ensure_ascii=False, indent=2))
            else:
                render_org_quota(current)
            return
        enabled = _flag_bool(args, "quota_enabled", "quota_disabled",
                             None, "member quota")
        apply_enabled = _flag_bool(args, "apply_enabled", "apply_disabled",
                                   None, "member quota apply")
        monthly = getattr(args, "monthly_quota", None)
        if enabled is None and apply_enabled is None and monthly is None:
            fail("quota set: nothing to change (use --quota-enabled/--quota-disabled, "
                 "--apply-enabled/--apply-disabled, --monthly-quota N)", 1)
        body = build_org_quota_body(current, enabled=enabled,
                                    apply_enabled=apply_enabled,
                                    monthly_quota=monthly)
        data = put_org_quota(client, ns, body)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print("updated organization quota settings")
        render_org_quota(body)
        return

    if action == "member-quota":
        if is_set:
            if not plain_refs:
                fail("usage: moark teems member-quota set <member>... "
                     "--base-quota-source organization|personal [--personal-quota N]", 1)
            members = fetch_all_members(client, ns)
            ids = []
            for ref in plain_refs:
                uid = resolve_member_id(client, ns, ref, members=members)
                if uid not in ids:
                    ids.append(uid)
            source = getattr(args, "base_quota_source", None)
            if not source:
                fail("member-quota set requires --base-quota-source organization|personal", 1)
            body = build_member_quota_body(
                ids, source, personal_quota=getattr(args, "personal_quota", None)
            )
            data = put_member_quota(client, ns, body)
            if json_out:
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
            print(f"updated base quota config for member(s) "
                  f"{', '.join(str(i) for i in ids)}: {body.get('base_quota_source')}")
            return
        if not refs:
            quota = fetch_member_quota(client, ns)
            if json_out:
                print(json.dumps(quota, ensure_ascii=False, indent=2))
            else:
                render_quota(quota)
            return
        if len(refs) != 1:
            fail("usage: moark teems member-quota [<member>] [set ...]", 1)
        member = resolve_member(client, ns, refs[0])
        if json_out:
            print(json.dumps(member.get("quota") or member, ensure_ascii=False, indent=2))
            return
        print(f"member: {member_label(member)} ({member.get('user_id')})")
        render_quota(member.get("quota") or {})
        return

    if action == "team-quota":
        if is_set:
            if len(plain_refs) != 1:
                fail("usage: moark teems team-quota set <team> --monthly-quota N|organization", 1)
            team = resolve_team(client, ns, plain_refs[0])
            raw = getattr(args, "monthly_quota", None)
            if raw is None:
                fail("team-quota set requires --monthly-quota N or organization/-1", 1)
            body = build_team_quota_body(raw)
            data = put_team_quota(client, ns, team.get("id"), body)
            if json_out:
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
            value = body["member_monthly_quota"]
            shown = "organization (inherit)" if value < 0 else str(value)
            print(f"set team {team_label(team)}#{team.get('id')} quota to {shown}")
            return
        if len(refs) != 1:
            fail("usage: moark teems team-quota <team>", 1)
        team = resolve_team(client, ns, refs[0])
        if json_out:
            print(json.dumps(team, ensure_ascii=False, indent=2))
            return
        value = team.get("member_monthly_quota")
        shown = "organization (inherit)" if value is None or value < 0 else str(value)
        render_pairs([
            ("team_id", team.get("id")),
            ("name", team.get("name")),
            ("member_monthly_quota", shown),
        ])
        return

    if action == "invite":
        role = normalize_invite_role(getattr(args, "role", None))
        data = fetch_invite_link(client, ns, role)
        token = data.get("invite")
        if not token:
            fail("the server returned no invite token", 2)
        link = f"{origin_of(client.base)}/organizations/{ns}/invite/{token}"
        if json_out:
            print(json.dumps(
                {"namespace": ns, "role": role, "invite": token, "link": link},
                ensure_ascii=False, indent=2,
            ))
            return
        render_pairs([
            ("namespace", ns),
            ("role", role),
            ("invite", token),
            ("link", link),
        ])
        return

    if action == "applies":
        query = build_teams_query(args)
        status = normalize_apply_status(getattr(args, "status", None))
        if status:
            query["status"] = status
        items, total = fetch_invite_applies(client, ns, query)
        if json_out:
            print(json.dumps({"total": total, "items": items},
                             ensure_ascii=False, indent=2))
            return
        if not items:
            print("no invite applications")
        else:
            render_applies(items)
        print(f"\ntotal: {total}")
        return

    if action == "settings":
        info = fetch_org(client, ns)
        if is_set:
            body = build_org_info_body(
                info,
                name=getattr(args, "name", None),
                details=getattr(args, "details", None),
                homepage=getattr(args, "homepage", None),
            )
            data = put_org(client, ns, body)
            if json_out:
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
            print("updated organization info")
            render_org_settings(body)
            return
        quota = {}
        try:
            quota = fetch_org_quota(client, ns)
        except MoarkError:
            quota = {}
        if json_out:
            print(json.dumps({"org": info, "quota": quota},
                             ensure_ascii=False, indent=2))
            return
        render_org_settings(info, quota)
        return

    if action == "model-config":
        if refs and lowered[0] == "services":
            keyword = getattr(args, "keyword", None)
            if not keyword and len(refs) > 1:
                keyword = " ".join(refs[1:])
            services = fetch_model_services(client, ns)
            if keyword:
                needle = str(keyword).lower()
                services = [
                    item for item in services
                    if needle in str(item.get("name") or "").lower()
                    or needle in str(item.get("ident") or "").lower()
                    or needle in str(item.get("service_id") or "").lower()
                ]
            if json_out:
                print(json.dumps(services, ensure_ascii=False, indent=2))
                return
            if not services:
                print("no services")
                return
            render_model_services(services)
            print(f"\ntotal: {len(services)}")
            return
        if is_set:
            mode = getattr(args, "model_limit_mode", None)
            if not mode:
                fail("model-config set requires --model-limit-mode all|custom", 1)
            body = build_org_model_body(mode, getattr(args, "service_ids", None))
            data = put_org_model_config(client, ns, body)
            if json_out:
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
            print("updated organization model-config")
            render_model_config(body)
            return
        config = fetch_model_config(client, ns)
        if json_out:
            print(json.dumps(config, ensure_ascii=False, indent=2))
        else:
            render_model_config(config)
        return

    if action == "member-default-config":
        if is_set:
            mode = getattr(args, "model_limit_mode", None)
            if not mode:
                fail("member-default-config set requires --model-limit-mode "
                     "organization|custom", 1)
            body = build_member_default_body(
                mode,
                service_ids=getattr(args, "service_ids", None),
                monthly_quota=getattr(args, "monthly_quota", None),
            )
            data = put_member_default_config(client, ns, body)
            if json_out:
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
            print("updated member default model-config")
            render_member_default_config(body)
            return
        config = fetch_member_default_config(client, ns)
        if json_out:
            print(json.dumps(config, ensure_ascii=False, indent=2))
        else:
            render_member_default_config(config)
        return

    if action == "team-model-config":
        if not plain_refs:
            fail("usage: moark teems team-model-config <team> [set "
                 "--model-limit-mode organization|custom [--service-ids A,B]]", 1)
        team = resolve_team(client, ns, plain_refs[0])
        if is_set:
            mode = getattr(args, "model_limit_mode", None)
            if not mode:
                fail("team-model-config set requires --model-limit-mode "
                     "organization|custom", 1)
            body = build_team_model_body(mode, getattr(args, "service_ids", None))
            data = put_team_model_config(client, ns, team.get("id"), body)
            if json_out:
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
            print(f"updated team {team_label(team)}#{team.get('id')} model-config")
            render_team(team, config=body)
            return
        config = fetch_team_model_config(client, ns, team.get("id"))
        if json_out:
            print(json.dumps(config, ensure_ascii=False, indent=2))
        else:
            render_team(team, config=config)
        return

    if action == "verify-code":
        scene = normalize_scene(getattr(args, "scene", None))
        data = post_verify_code(client, ns, scene)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"sent verification code for scene {scene}")
        return

    if action == "transfer-owner":
        if len(refs) != 1:
            fail("usage: moark teems transfer-owner <member> --code <code>", 1)
        code = getattr(args, "code", None)
        if not code:
            fail("transfer-owner requires --code (get it via "
                 "`moark teems verify-code --scene TRANSFER_ORG`)", 1)
        uid = resolve_member_id(client, ns, refs[0])
        data = put_transfer_owner(client, ns, uid, code)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"transferred owner of {ns} to user {uid}")
        return

    if action == "dissolve":
        code = getattr(args, "code", None)
        if not code:
            fail("dissolve requires --code (get it via `moark teems verify-code "
                 "--scene DISSOLVE_ORG`)", 1)
        if not getattr(args, "yes", False):
            if not sys.stdin.isatty():
                fail("refusing to dissolve organization without --yes "
                     "(stdin is not a TTY)", 1)
            print(f"Dissolve organization {ns}? This cannot be undone.")
            if input("Type the namespace to confirm: ").strip() != ns:
                fail("confirmation did not match; aborted", 1)
        data = delete_org(client, ns, code)
        if json_out:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        print(f"dissolved organization {ns}")
        return

