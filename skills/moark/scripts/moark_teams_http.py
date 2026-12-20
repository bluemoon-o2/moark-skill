"""HTTP fetchers and mutations for organization, team and member endpoints."""
def fetch_org(client, ns):
    data = client.request("GET", f"/{ns}/organizations")
    return data if isinstance(data, dict) else {}


def fetch_org_quota(client, ns):
    data = client.request("GET", f"/{ns}/org/quota")
    return data if isinstance(data, dict) else {}


def fetch_member_quota(client, ns):
    data = client.request("GET", f"/{ns}/member/quota")
    return data if isinstance(data, dict) else {}


def fetch_model_config(client, ns):
    data = client.request("GET", f"/{ns}/org/model-config")
    return data if isinstance(data, dict) else {}


def fetch_model_services(client, ns):
    data = client.request("GET", f"/{ns}/org/model-config/services")
    if isinstance(data, dict):
        data = data.get("items") or data.get("data") or []
    return data if isinstance(data, list) else []


def fetch_member_default_config(client, ns):
    data = client.request("GET", f"/{ns}/org/member-default-config")
    return data if isinstance(data, dict) else {}


def fetch_team_model_config(client, ns, team_id):
    data = client.request("GET", f"/{ns}/org/teams/{team_id}/model-config")
    return data if isinstance(data, dict) else {}


def fetch_invite_link(client, ns, role):
    data = client.request("GET", f"/{ns}/members/invite/link", query={"role": role})
    return data if isinstance(data, dict) else {"invite": data}


def fetch_invite_applies(client, ns, query):
    data = client.request("GET", f"/{ns}/invite/apply/list", query=query)
    if isinstance(data, dict):
        items = data.get("items") or data.get("data") or []
        total = data.get("total")
        return items, (len(items) if total is None else total)
    items = data or []
    return items, len(items)


def fetch_member_stats(client, ns, query):
    stats_query = {
        key: value for key, value in (query or {}).items()
        if key not in ("page", "size")
    }
    data = client.request("GET", f"/{ns}/org/members/statistics", query=stats_query)
    return data if isinstance(data, dict) else {}


def post_team(client, ns, body):
    return client.request("POST", f"/{ns}/org/teams", body=body)


def put_team(client, ns, team_id, body):
    return client.request("PUT", f"/{ns}/org/teams/{team_id}", body=body)


def put_team_quota(client, ns, team_id, body):
    return client.request("PUT", f"/{ns}/org/teams/{team_id}/quota", body=body)


def put_team_member(client, ns, team_id, user_id):
    return client.request(
        "PUT", f"/{ns}/org/teams/{team_id}/members/{user_id}"
    )


def delete_team_member(client, ns, team_id, user_id):
    return client.request(
        "DELETE", f"/{ns}/org/teams/{team_id}/members/{user_id}"
    )


def put_team_leader(client, ns, team_id, user_id):
    return client.request(
        "PUT", f"/{ns}/org/teams/{team_id}/leader/{user_id}"
    )


def delete_team_leader(client, ns, team_id):
    return client.request("DELETE", f"/{ns}/org/teams/{team_id}/leader")


def put_member_role(client, ns, user_id, role):
    return client.request(
        "PUT", f"/{ns}/org/members/{user_id}", body={"role": role}
    )


def put_member_status(client, ns, user_id, status):
    return client.request(
        "PUT", f"/{ns}/org/members/status/{user_id}", query={"status": status}
    )


def put_member_remark(client, ns, user_id, remark):
    return client.request(
        "PUT", f"/{ns}/org/members/{user_id}/remark-name",
        body={"remark_name": remark},
    )


def put_member_quota(client, ns, body):
    return client.request("PUT", f"/{ns}/org/members/quota", body=body)


def delete_org_member(client, ns, user_id):
    return client.request("DELETE", f"/{ns}/org/members/{user_id}")


def put_org(client, ns, body):
    return client.request("PUT", f"/{ns}/organizations", body=body)


def delete_org(client, ns, code):
    return client.request("DELETE", f"/{ns}/organizations", query={"code": code})


def put_org_quota(client, ns, body):
    return client.request("PUT", f"/{ns}/org/quota", body=body)


def put_org_model_config(client, ns, body):
    return client.request("PUT", f"/{ns}/org/model-config", body=body)


def put_team_model_config(client, ns, team_id, body):
    return client.request(
        "PUT", f"/{ns}/org/teams/{team_id}/model-config", body=body
    )


def put_member_default_config(client, ns, body):
    return client.request("PUT", f"/{ns}/org/member-default-config", body=body)


def post_verify_code(client, ns, scene):
    return client.request("POST", f"/{ns}/org/verify-code", body={"scene": scene})


def put_transfer_owner(client, ns, user_id, code):
    return client.request(
        "PUT", f"/{ns}/org/owner", body={"user_id": user_id, "code": code}
    )


