def test_health_returns_trace_id(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["status"] == "ok"
    assert payload["trace_id"].startswith("trc_")
    assert response.headers["x-trace-id"] == payload["trace_id"]


def test_write_requires_idempotency_key(client):
    response = client.post("/api/v1/sessions", json={})
    assert response.status_code == 400
    assert response.json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_idempotency_replay_and_reuse(client, keyFactory):
    key = keyFactory()
    first = client.post("/api/v1/sessions", json={}, headers={"Idempotency-Key": key})
    assert first.status_code == 201
    sessionId = first.json()["data"]["id"]

    second = client.post("/api/v1/sessions", json={}, headers={"Idempotency-Key": key})
    assert second.status_code == 201
    assert second.headers.get("idempotent-replayed") == "true"
    assert second.json()["data"]["id"] == sessionId

    conflictResponse = client.post(
        "/api/v1/sessions", json={"foo": "bar"}, headers={"Idempotency-Key": key}
    )
    assert conflictResponse.status_code == 409
    assert conflictResponse.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_session_draft_flow(client, keyFactory):
    created = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    )
    sessionId = created.json()["data"]["id"]

    saved = client.put(
        f"/api/v1/sessions/{sessionId}/draft",
        json={"repo_url": "https://github.com/pallets/click", "requirement": "修复空输入"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert saved.status_code == 200
    assert saved.json()["data"]["requirement"] == "修复空输入"

    detail = client.get(f"/api/v1/sessions/{sessionId}")
    assert detail.status_code == 200
    assert detail.json()["data"]["draft"]["repo_url"] == "https://github.com/pallets/click"

    listing = client.get("/api/v1/sessions?limit=100")
    assert listing.status_code == 200
    assert any(item["id"] == sessionId for item in listing.json()["data"])


def test_settings_patch_and_validation(client, keyFactory):
    current = client.get("/api/v1/settings")
    assert current.status_code == 200
    assert "deepseek_api_key" not in current.json()["data"]

    updated = client.patch(
        "/api/v1/settings",
        json={"max_retry_rounds": 2, "task_timeout_sec": 600, "container_timeout_sec": 300},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["max_retry_rounds"] == 2

    forbidden = client.patch(
        "/api/v1/settings",
        json={"deepseek_api_key": "leak"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert forbidden.status_code == 422
    assert forbidden.json()["code"] == "VALIDATION_ERROR"

    inconsistent = client.patch(
        "/api/v1/settings",
        json={"container_timeout_sec": 600, "task_timeout_sec": 300},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert inconsistent.status_code == 422


def test_create_task_rejects_invalid_repo(client, keyFactory):
    created = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    )
    sessionId = created.json()["data"]["id"]
    response = client.post(
        f"/api/v1/sessions/{sessionId}/tasks",
        json={"repo_url": "https://gitlab.com/a/b", "requirement": "修复缺陷"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_create_task_missing_deepseek_returns_503(client, keyFactory):
    runtime = client.app.state.runtime

    async def fakeCheck():
        return {
            "docker": {"status": "unavailable", "message": None},
            "deepseek": {"status": "not_configured", "message": None},
        }

    runtime.preflight.check = fakeCheck

    created = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    )
    sessionId = created.json()["data"]["id"]
    response = client.post(
        f"/api/v1/sessions/{sessionId}/tasks",
        json={"repo_url": "https://github.com/pallets/click", "requirement": "修复空输入缺陷"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 503
    assert response.json()["code"] == "ENVIRONMENT_UNAVAILABLE"

    detail = client.get(f"/api/v1/sessions/{sessionId}").json()["data"]
    assert detail["task_count"] == 0


def test_not_found_envelope(client):
    response = client.get("/api/v1/sessions/sess_missing")
    assert response.status_code == 404
    payload = response.json()
    assert payload["code"] == "NOT_FOUND"
    assert payload["trace_id"].startswith("trc_")


def test_non_json_body_rejected(client, keyFactory):
    response = client.post(
        "/api/v1/sessions",
        content="hello",
        headers={
            "Content-Type": "text/plain",
            "Idempotency-Key": keyFactory(),
        },
    )
    assert response.status_code == 415
    assert response.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_malformed_json_returns_bad_request(client, keyFactory):
    response = client.post(
        "/api/v1/sessions",
        content="{bad json",
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": keyFactory(),
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_sessions_pagination_and_limit_boundaries(client, keyFactory):
    for _ in range(2):
        created = client.post(
            "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
        )
        assert created.status_code == 201

    first = client.get("/api/v1/sessions?limit=1")
    assert first.status_code == 200
    firstPayload = first.json()
    assert len(firstPayload["data"]) == 1
    assert firstPayload["pagination"]["has_more"] is True
    cursor = firstPayload["pagination"]["next_cursor"]
    assert cursor

    second = client.get(f"/api/v1/sessions?limit=1&cursor={cursor}")
    assert second.status_code == 200
    assert len(second.json()["data"]) == 1
    assert second.json()["data"][0]["id"] != firstPayload["data"][0]["id"]


def test_project_summary_history_api(client):
    runtime = client.app.state.runtime
    record = runtime.store.saveProjectSummary(
        {
            "repo_url": "https://github.com/octocat/Hello-World",
            "full_name": "octocat/Hello-World",
            "name": "Hello-World",
            "owner": "octocat",
            "description": "示例仓库的中文定位。",
            "summary": "## 项目概况\n用于演示的示例仓库。",
            "summary_source": "llm",
            "stars": 4067,
            "forks": 7992,
            "watchers": 1752,
            "open_issues": 0,
            "branches": {"count": 1, "approximate": False, "default_branch": "master", "note": None},
            "language": "Python",
            "license": {"spdx_id": "MIT", "name": "MIT License"},
            "topics": [],
            "updated_at": "2026-12-12T12:18:04Z",
            "pushed_at": None,
            "created_at": None,
            "archived": False,
            "html_url": "https://github.com/octocat/Hello-World",
            "fetched_at": "2026-12-13T08:00:00Z",
            "cached": False,
        }
    )

    listing = client.get("/api/v1/repos/summaries?limit=10")
    assert listing.status_code == 200
    items = listing.json()["data"]
    assert [item["id"] for item in items] == [record["id"]]
    assert items[0]["full_name"] == "octocat/Hello-World"
    assert items[0]["tagline"] == "示例仓库的中文定位。"

    detail = client.get(f"/api/v1/repos/summaries/{record['id']}")
    assert detail.status_code == 200
    assert detail.json()["data"]["summary"].startswith("## 项目概况")

    missing = client.get("/api/v1/repos/summaries/psum_missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    for badLimit in ("0", "101", "abc"):
        response = client.get(f"/api/v1/sessions?limit={badLimit}")
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"
