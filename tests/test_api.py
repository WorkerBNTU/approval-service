from tests.conftest import auth_headers


def test_health_and_ready(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"


def test_create_list_and_get_request(client):
    workspace_id = "ws_1"
    headers = auth_headers(workspace_id)

    payload = {
        "sourceType": "publication",
        "sourceId": "pub_123",
        "title": "Instagram reel draft",
        "description": "Needs final approval",
        "reviewerUserIds": ["usr_1", "usr_2"],
    }
    create_response = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json=payload,
        headers=headers,
    )
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["status"] == "pending"
    assert created["workspaceId"] == workspace_id
    assert created["reviewerUserIds"] == ["usr_1", "usr_2"]

    list_response = client.get(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        headers=headers,
    )
    assert list_response.status_code == 200
    assert list_response.json()["total"] == 1

    get_response = client.get(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{created['id']}",
        headers=headers,
    )
    assert get_response.status_code == 200
    assert get_response.json()["id"] == created["id"]


def test_workspace_isolation(client):
    workspace_a = "ws_a"
    workspace_b = "ws_b"
    headers_a = auth_headers(workspace_a)

    create_response = client.post(
        f"/api/v1/workspaces/{workspace_a}/approval-requests",
        json={
            "sourceType": "scenario",
            "sourceId": "sc_1",
            "title": "Scenario draft",
            "reviewerUserIds": ["usr_1"],
        },
        headers=headers_a,
    )
    request_id = create_response.json()["id"]

    other_workspace_headers = auth_headers(workspace_b, actions="approval:read")
    get_response = client.get(
        f"/api/v1/workspaces/{workspace_b}/approval-requests/{request_id}",
        headers=other_workspace_headers,
    )
    assert get_response.status_code == 404


def test_approve_reject_cancel_flow(client):
    workspace_id = "ws_flow"
    headers = auth_headers(workspace_id)

    create_response = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json={
            "sourceType": "edit",
            "sourceId": "edit_1",
            "title": "Edit draft",
            "reviewerUserIds": ["usr_1"],
        },
        headers=headers,
    )
    request_id = create_response.json()["id"]

    approve_response = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/approve",
        json={"comment": "Approved"},
        headers=headers,
    )
    assert approve_response.status_code == 200
    assert approve_response.json()["status"] == "approved"
    assert approve_response.json()["decision"] == {"comment": "Approved"}

    reject_response = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/reject",
        json={"reason": "Too late"},
        headers=headers,
    )
    assert reject_response.status_code == 409

    create_response_2 = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json={
            "sourceType": "external",
            "sourceId": "ext_1",
            "title": "External draft",
            "reviewerUserIds": ["usr_2"],
        },
        headers=headers,
    )
    request_id_2 = create_response_2.json()["id"]

    reject_response_2 = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{request_id_2}/reject",
        json={"reason": "Brand tone is wrong"},
        headers=headers,
    )
    assert reject_response_2.status_code == 200
    assert reject_response_2.json()["status"] == "rejected"

    create_response_3 = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json={
            "sourceType": "publication",
            "sourceId": "pub_999",
            "title": "To cancel",
            "reviewerUserIds": ["usr_3"],
        },
        headers=headers,
    )
    request_id_3 = create_response_3.json()["id"]

    cancel_headers = auth_headers(workspace_id, actions="approval:read,approval:cancel")
    cancel_response = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{request_id_3}/cancel",
        json={"reason": "Draft was removed"},
        headers=cancel_headers,
    )
    assert cancel_response.status_code == 200
    assert cancel_response.json()["status"] == "cancelled"


def test_idempotency_on_create(client):
    workspace_id = "ws_idem"
    headers = {
        **auth_headers(workspace_id),
        "Idempotency-Key": "create-key-1",
    }
    payload = {
        "sourceType": "publication",
        "sourceId": "pub_idem",
        "title": "Idempotent draft",
        "reviewerUserIds": ["usr_1"],
    }

    first = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json=payload,
        headers=headers,
    )
    second = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json=payload,
        headers=headers,
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    list_response = client.get(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        headers=auth_headers(workspace_id),
    )
    assert list_response.json()["total"] == 1


def test_idempotency_conflict(client):
    workspace_id = "ws_idem_conflict"
    headers = {
        **auth_headers(workspace_id),
        "Idempotency-Key": "same-key",
    }

    first_payload = {
        "sourceType": "publication",
        "sourceId": "pub_a",
        "title": "First",
        "reviewerUserIds": ["usr_1"],
    }
    second_payload = {
        "sourceType": "publication",
        "sourceId": "pub_b",
        "title": "Second",
        "reviewerUserIds": ["usr_1"],
    }

    client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json=first_payload,
        headers=headers,
    )
    conflict = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json=second_payload,
        headers=headers,
    )
    assert conflict.status_code == 409


def test_idempotency_decision_scope_per_request(client):
    """Один Idempotency-Key + одинаковое тело на разных заявках не смешивают ответы."""
    workspace_id = "ws_idem_decide"
    headers = auth_headers(workspace_id)
    idem_headers = {**headers, "Idempotency-Key": "approve-same-comment"}

    def create(title: str) -> str:
        response = client.post(
            f"/api/v1/workspaces/{workspace_id}/approval-requests",
            json={
                "sourceType": "publication",
                "sourceId": f"src_{title}",
                "title": title,
                "reviewerUserIds": ["usr_1"],
            },
            headers=headers,
        )
        assert response.status_code == 201
        return response.json()["id"]

    request_a = create("Draft A")
    request_b = create("Draft B")

    approve_a = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{request_a}/approve",
        json={"comment": "Approved"},
        headers=idem_headers,
    )
    approve_b = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests/{request_b}/approve",
        json={"comment": "Approved"},
        headers=idem_headers,
    )

    assert approve_a.status_code == 200
    assert approve_b.status_code == 200
    assert approve_a.json()["id"] == request_a
    assert approve_b.json()["id"] == request_b
    assert approve_a.json()["status"] == "approved"
    assert approve_b.json()["status"] == "approved"


def test_permissions(client):
    workspace_id = "ws_perm"
    read_only_headers = auth_headers(workspace_id, actions="approval:read")

    create_response = client.post(
        f"/api/v1/workspaces/{workspace_id}/approval-requests",
        json={
            "sourceType": "publication",
            "sourceId": "pub_perm",
            "title": "Perm test",
            "reviewerUserIds": ["usr_1"],
        },
        headers=read_only_headers,
    )
    assert create_response.status_code == 403
