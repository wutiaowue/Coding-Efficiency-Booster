import json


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


def test_favorites_add_list_and_delete(client, keyFactory):
    created = client.post(
        "/api/v1/favorites",
        json={
            "full_name": "pallets/click",
            "tagline": "命令行框架",
            "language": "Python",
            "stars": 15000,
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert created.status_code == 201
    favorite = created.json()["data"]
    assert favorite["full_name"] == "pallets/click"
    assert favorite["repo_url"] == "https://github.com/pallets/click"
    assert favorite["cover_url"].startswith("https://github.com/pallets.png")
    assert favorite["tagline"] == "命令行框架"

    listing = client.get("/api/v1/favorites")
    assert listing.status_code == 200
    items = listing.json()["data"]
    assert [item["id"] for item in items] == [favorite["id"]]

    # 重复收藏同一仓库不会产生重复记录，返回同一个收藏 ID
    again = client.post(
        "/api/v1/favorites",
        json={"full_name": "pallets/click", "tagline": "更新后的简介"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert again.status_code == 201
    assert again.json()["data"]["id"] == favorite["id"]
    assert again.json()["data"]["tagline"] == "更新后的简介"
    assert len(client.get("/api/v1/favorites").json()["data"]) == 1

    deleted = client.delete(
        f"/api/v1/favorites/{favorite['id']}",
        headers={"Idempotency-Key": keyFactory()},
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/favorites").json()["data"] == []

    missing = client.delete(
        "/api/v1/favorites/fav_missing",
        headers={"Idempotency-Key": keyFactory()},
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    invalid = client.post(
        "/api/v1/favorites",
        json={"full_name": "not-a-repo"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "VALIDATION_ERROR"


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


class FakeAiChat:
    """仅实现流式对话接口的模型替身。"""

    def __init__(self, deltas=None, error=None, configured=True):
        self.provider = "deepseek"
        self.model = "deepseek-flash"
        self.configured = configured
        self.deltas = deltas or []
        self.error = error
        self.messages = []

    async def streamReply(self, messages, *, temperature=None, maxTokens=None):
        self.messages = messages
        if self.error is not None:
            raise self.error
        for text in self.deltas:
            yield text


AI_OVERVIEW = {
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
    "license": None,
    "topics": [],
    "updated_at": "2026-12-12T12:18:04Z",
    "pushed_at": None,
    "created_at": None,
    "archived": False,
    "html_url": "https://github.com/octocat/Hello-World",
    "fetched_at": "2026-12-13T08:00:00Z",
    "cached": False,
}


def test_ai_chat_stream_and_history(client, keyFactory):
    runtime = client.app.state.runtime
    runtime.store.saveProjectSummary(dict(AI_OVERVIEW))
    runtime.aiChat = FakeAiChat(["你好", "，这是回答"])

    response = client.post(
        "/api/v1/ai/chat/stream",
        json={
            "repo": "octocat/Hello-World",
            "content": "这个项目是做什么的？",
            "quotes": ["Flask 是一个轻量级框架"],
            "attachments": [
                {"name": "notes.txt", "kind": "text", "size": 10, "text": "附加说明"}
            ],
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assert "event: start" in response.text
    assert "event: delta" in response.text
    assert "event: done" in response.text

    system = runtime.aiChat.messages[0]
    assert system["role"] == "system"
    assert "octocat/Hello-World" in system["content"]
    user = runtime.aiChat.messages[-1]
    assert user["role"] == "user"
    assert "引用内容" in user["content"]
    assert "附加说明" in user["content"]

    history = client.get("/api/v1/ai/chat/history?repo=octocat/Hello-World")
    assert history.status_code == 200
    data = history.json()["data"]
    assert data["conversation_id"]
    assert data["title"] == "这个项目是做什么的？"
    assert data["model"] == "deepseek-flash"
    assert data["configured"] is True
    assert [message["role"] for message in data["messages"]] == ["user", "assistant"]
    assert data["messages"][0]["quotes"] == ["Flask 是一个轻量级框架"]
    assert data["messages"][0]["attachments"] == [
        {"name": "notes.txt", "kind": "text", "size": 10}
    ]
    assert "text" not in data["messages"][0]["attachments"][0]


def test_ai_chat_image_attachment_is_multimodal(client, keyFactory):
    runtime = client.app.state.runtime
    runtime.aiChat = FakeAiChat(["收到图片"])
    response = client.post(
        "/api/v1/ai/chat/stream",
        json={
            "repo": "octocat/Hello-World",
            "content": "这张截图说明了什么？",
            "attachments": [
                {
                    "name": "shot.png",
                    "kind": "image",
                    "size": 100,
                    "data_url": "data:image/png;base64,AAAA",
                }
            ],
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    user = runtime.aiChat.messages[-1]
    assert isinstance(user["content"], list)
    assert user["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,AAAA"},
    }


def test_ai_chat_stream_error_persists_error_message(client, keyFactory):
    from app.services.ai_chat import AiChatError

    runtime = client.app.state.runtime
    runtime.aiChat = FakeAiChat(error=AiChatError("AI_CHAT_FAILED", "AI 模型调用失败"))
    response = client.post(
        "/api/v1/ai/chat/stream",
        json={"repo": "octocat/Hello-World", "content": "你好"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assert "event: error" in response.text

    history = client.get("/api/v1/ai/chat/history?repo=octocat/Hello-World").json()["data"]
    assert history["messages"][-1]["role"] == "assistant"
    assert history["messages"][-1]["status"] == "error"
    assert history["messages"][-1]["error"] == "AI 模型调用失败"


def test_ai_conversation_list_modes_and_filters(client):
    runtime = client.app.state.runtime
    store = runtime.store
    first = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "问题 A", "本机用户"
    )
    second = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "问题 B", "本机用户"
    )
    third = store.createAiConversation(
        "pallets/flask", "pallets/flask", "Flask 问题", "本机用户"
    )
    for item, stamp in (
        (first, "2026-12-13T10:00:00Z"),
        (second, "2026-12-13T12:00:00Z"),
        (third, "2026-12-13T11:00:00Z"),
    ):
        store._db.execute(
            "UPDATE ai_conversations SET updated_at = ? WHERE id = ?",
            (stamp, item["id"]),
        )
    store._db.commit()

    latest = client.get("/api/v1/ai/conversations?mode=latest&page=1&page_size=10")
    assert latest.status_code == 200
    latestData = latest.json()["data"]
    assert [item["id"] for item in latestData["items"]] == [
        second["id"],
        third["id"],
        first["id"],
    ]
    assert latestData["groups"] == []
    assert latestData["pagination"]["total"] == 3

    grouped = client.get("/api/v1/ai/conversations?mode=grouped&page=1&page_size=10")
    assert grouped.status_code == 200
    groupedData = grouped.json()["data"]
    assert [group["repo_full_name"] for group in groupedData["groups"]] == [
        "octocat/Hello-World",
        "pallets/flask",
    ]
    assert [record["id"] for record in groupedData["groups"][0]["records"]] == [
        second["id"],
        first["id"],
    ]
    assert groupedData["pagination"]["total"] == 2

    filtered = client.get("/api/v1/ai/conversations?mode=latest&q=Flask")
    assert [item["id"] for item in filtered.json()["data"]["items"]] == [third["id"]]

    repoFiltered = client.get("/api/v1/ai/conversations?mode=latest&repo=pallets/flask")
    assert [item["id"] for item in repoFiltered.json()["data"]["items"]] == [third["id"]]

    assert client.get("/api/v1/ai/conversations?mode=unknown").status_code == 422
    assert client.get("/api/v1/ai/conversations?page_size=101").status_code == 422


def test_ai_history_by_conversation_id(client):
    runtime = client.app.state.runtime
    store = runtime.store
    target = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "指定对话", "本机用户"
    )
    store.appendAiMessage(target["id"], "user", "指定问题")
    latest = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "更新对话", "本机用户"
    )

    default = client.get("/api/v1/ai/chat/history?repo=octocat/Hello-World")
    assert default.status_code == 200
    assert default.json()["data"]["conversation_id"] == latest["id"]

    explicit = client.get(
        f"/api/v1/ai/chat/history?repo=octocat/Hello-World&conversation_id={target['id']}"
    )
    assert explicit.status_code == 200
    explicitData = explicit.json()["data"]
    assert explicitData["title"] == "指定对话"
    assert [message["content"] for message in explicitData["messages"]] == ["指定问题"]

    mismatch = client.get(
        f"/api/v1/ai/chat/history?repo=pallets/flask&conversation_id={target['id']}"
    )
    assert mismatch.status_code == 404


def test_ai_stream_continues_existing_conversation(client, keyFactory):
    runtime = client.app.state.runtime
    runtime.aiChat = FakeAiChat(["继续回答"])
    first = client.post(
        "/api/v1/ai/chat/stream",
        json={"repo": "octocat/Hello-World", "content": "第一问"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert first.status_code == 200
    conversationId = None
    for line in first.text.splitlines():
        if line.startswith("data:") and '"conversation_id"' in line:
            conversationId = json.loads(line[5:].strip())["conversation_id"]
            break
    assert conversationId

    runtime.aiChat = FakeAiChat(["第二段回答"])
    second = client.post(
        "/api/v1/ai/chat/stream",
        json={
            "repo": "octocat/Hello-World",
            "conversation_id": conversationId,
            "content": "第二问",
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert second.status_code == 200
    assert f'"conversation_id": "{conversationId}"' in second.text

    history = client.get(
        f"/api/v1/ai/chat/history?repo=octocat/Hello-World&conversation_id={conversationId}"
    ).json()["data"]
    assert [message["content"] for message in history["messages"]] == [
        "第一问",
        "继续回答",
        "第二问",
        "第二段回答",
    ]


def test_ai_chat_unconfigured_returns_503(client, keyFactory):
    runtime = client.app.state.runtime
    runtime.aiChat = FakeAiChat(configured=False)
    response = client.post(
        "/api/v1/ai/chat/stream",
        json={"repo": "octocat/Hello-World", "content": "你好"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 503
    assert response.json()["code"] == "AI_CHAT_NOT_CONFIGURED"


def test_ai_chat_docx_attachment_is_parsed(client, keyFactory):
    import base64
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>文档中的需求说明</w:t></w:r></w:p></w:body></w:document>",
        )
    runtime = client.app.state.runtime
    runtime.aiChat = FakeAiChat(["收到文档"])
    response = client.post(
        "/api/v1/ai/chat/stream",
        json={
            "repo": "octocat/Hello-World",
            "content": "根据文档总结需求",
            "attachments": [
                {
                    "name": "需求.docx",
                    "kind": "document",
                    "size": 128,
                    "file_base64": base64.b64encode(buffer.getvalue()).decode("ascii"),
                }
            ],
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    user = runtime.aiChat.messages[-1]
    assert "文档中的需求说明" in user["content"]


def test_sessions_limit_validation(client):
    for badLimit in ("0", "101", "abc"):
        response = client.get(f"/api/v1/sessions?limit={badLimit}")
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"


def test_session_pin_api(client, keyFactory):
    first = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    second = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]

    pinned = client.patch(
        f"/api/v1/sessions/{first}",
        json={"pinned": True},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert pinned.status_code == 200
    assert pinned.json()["data"]["pinned"] is True
    assert pinned.json()["data"]["id"] == first

    listing = client.get("/api/v1/sessions?limit=100").json()["data"]
    assert listing[0]["id"] == first
    assert listing[0]["pinned"] is True
    assert listing[1]["pinned"] is False

    unpinned = client.patch(
        f"/api/v1/sessions/{first}",
        json={"pinned": False},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert unpinned.status_code == 200
    assert unpinned.json()["data"]["pinned"] is False
    assert all(item["pinned"] is False for item in client.get("/api/v1/sessions").json()["data"])

    missing = client.patch(
        "/api/v1/sessions/sess_missing",
        json={"pinned": True},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    invalid = client.patch(
        f"/api/v1/sessions/{second}",
        json={},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "VALIDATION_ERROR"


def test_session_rename_api(client, keyFactory):
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]

    renamed = client.patch(
        f"/api/v1/sessions/{sessionId}/title",
        json={"title": "  重命名后的会话  "},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["id"] == sessionId
    assert renamed.json()["data"]["title"] == "重命名后的会话"
    assert client.get(f"/api/v1/sessions/{sessionId}").json()["data"]["title"] == "重命名后的会话"

    empty = client.patch(
        f"/api/v1/sessions/{sessionId}/title",
        json={"title": "   "},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert empty.status_code == 422
    assert empty.json()["code"] == "VALIDATION_ERROR"

    missing = client.patch(
        "/api/v1/sessions/sess_missing/title",
        json={"title": "新标题"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"


def test_project_summary_pin_and_delete_api(client, keyFactory):
    runtime = client.app.state.runtime
    record = runtime.store.saveProjectSummary(dict(AI_OVERVIEW))
    pinned = client.patch(
        f"/api/v1/repos/summaries/{record['id']}",
        json={"pinned": True},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert pinned.status_code == 200
    assert pinned.json()["data"] == {"id": record["id"], "pinned": True}

    listing = client.get("/api/v1/repos/summaries?limit=10").json()["data"]
    assert listing[0]["id"] == record["id"]
    assert listing[0]["pinned"] is True

    renamed = client.patch(
        f"/api/v1/repos/summaries/{record['id']}/title",
        json={"display_name": "  我的历史总结  "},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"] == {"id": record["id"], "display_name": "我的历史总结"}
    assert client.get("/api/v1/repos/summaries?limit=10").json()["data"][0]["display_name"] == "我的历史总结"

    emptyName = client.patch(
        f"/api/v1/repos/summaries/{record['id']}/title",
        json={"display_name": "   "},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert emptyName.status_code == 422
    assert emptyName.json()["code"] == "VALIDATION_ERROR"

    deleted = client.delete(
        f"/api/v1/repos/summaries/{record['id']}",
        headers={"Idempotency-Key": keyFactory()},
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/repos/summaries?limit=10").json()["data"] == []
    assert client.get(f"/api/v1/repos/summaries/{record['id']}").status_code == 404

    again = client.delete(
        f"/api/v1/repos/summaries/{record['id']}",
        headers={"Idempotency-Key": keyFactory()},
    )
    assert again.status_code == 404
    assert again.json()["code"] == "NOT_FOUND"

    missingPin = client.patch(
        "/api/v1/repos/summaries/psum_missing",
        json={"pinned": True},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert missingPin.status_code == 404

def test_recommendations_api(client, monkeypatch):
    runtime = client.app.state.runtime
    monkeypatch.setattr(
        runtime.store,
        "listHistorySignals",
        lambda taskLimit=200, summaryLimit=50: {
            "tasks": [
                {
                    "repo_url": "https://github.com/pallets/flask",
                    "language": "python",
                    "requirement": "新增推荐接口并补充 fastapi 测试",
                }
            ],
            "summaries": [],
        },
    )
    calls = []

    def fakeFetch(url, token, timeout):
        calls.append(url)
        return (
            {
                "items": [
                    {
                        "full_name": "owner/recommended",
                        "html_url": "https://github.com/owner/recommended",
                        "language": "Python",
                        "topics": ["flask"],
                        "description": "推荐服务示例",
                        "stargazers_count": 3200,
                        "fork": False,
                        "archived": False,
                    }
                ]
            },
            {},
        )

    monkeypatch.setattr(runtime.recommendation, "_fetchJson", fakeFetch)

    async def fakeAbouts(items):
        return [
            {
                "description": f"{item['full_name']} 的中文简介",
                "description_source": "llm",
                "note": None,
            }
            for item in items
        ]

    monkeypatch.setattr(runtime.repoOverview, "attachAbouts", fakeAbouts)

    response = client.get("/api/v1/recommendations?limit=6")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["items"][0]["full_name"] == "owner/recommended"
    assert data["items"][0]["intro"] == "owner/recommended 的中文简介"
    assert data["items"][0]["match_score"] >= 45
    assert data["items"][0]["repo_url"].startswith("https://github.com/")
    assert data["reason"] is None
    assert data["cached"] is False
    assert data["profile"]["languages"][0]["name"] == "Python"
    assert calls

    cachedData = client.get("/api/v1/recommendations").json()["data"]
    assert cachedData["cached"] is True

    assert client.get("/api/v1/recommendations?limit=7").status_code == 422

def test_repo_preview_does_not_write_history(client, monkeypatch):
    runtime = client.app.state.runtime
    overview = dict(AI_OVERVIEW)

    monkeypatch.setattr(
        runtime.repoOverview,
        "getOverview",
        lambda repoInput, forceRefresh=False: dict(overview, cached=False),
    )

    async def fakeAbout(data):
        return dict(
            data,
            description="一个用于演示 GitHub 基础操作的示例仓库。",
            description_source="llm",
            summary=None,
            summary_source=None,
        )

    monkeypatch.setattr(runtime.repoOverview, "attachAbout", fakeAbout)

    response = client.get("/api/v1/repos/preview?repo_url=octocat/Hello-World")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["description"] == "一个用于演示 GitHub 基础操作的示例仓库。"
    assert data["description_source"] == "llm"
    # 弹窗只展示简体中文 About，不返回 5 章节项目总结
    assert data["summary"] is None
    # 预览不写入历史总结记录
    assert runtime.store.listProjectSummaries(10) == []

def test_workbench_chat_message_api(client, keyFactory, monkeypatch):
    from app.sessions.models import TaskRecord

    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]

    async def fakeCreateTask(sid, repoUrl, requirement):
        task = TaskRecord(
            id="task_chat_api",
            session_id=sid,
            trace_id="trc_chat_api",
            repo_url=repoUrl,
            requirement=requirement,
            config_snapshot={},
        )
        await runtime.store.addTask(sid, task)
        return task

    monkeypatch.setattr(runtime.taskManager, "createTask", fakeCreateTask)

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "修复 https://github.com/pallets/click 的空输入缺陷"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["intent"] == "new_task"
    assert data["task_id"] == "task_chat_api"
    assert data["user_message"]["kind"] == "user_task"

    listing = client.get(f"/api/v1/sessions/{sessionId}/messages")
    assert listing.status_code == 200
    items = listing.json()["data"]
    assert [item["kind"] for item in items] == ["user_task", "assistant_task"]
    assert items[1]["task_id"] == "task_chat_api"

    assert client.get("/api/v1/sessions/sess_missing/messages").status_code == 404
    assert (
        client.post(
            f"/api/v1/sessions/{sessionId}/messages",
            json={"content": ""},
            headers={"Idempotency-Key": keyFactory()},
        ).status_code
        == 422
    )


def test_workbench_chat_favorite_api(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]

    async def fakeAddClassify(history, text):
        return {
            "intent": "favorite_add",
            "reason": "用户要求收藏项目",
            "full_name": "pallets/click",
            "repo_url": "",
        }

    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeAddClassify)
    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "帮我收藏 pallets/click"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["intent"] == "favorite_add"
    assert data["task_id"] is None
    assert data["user_message"]["kind"] == "user_favorite"
    assert data["assistant_message"]["kind"] == "assistant_favorite"
    assert [item["full_name"] for item in client.get("/api/v1/favorites").json()["data"]] == [
        "pallets/click"
    ]

    async def fakeRemoveClassify(history, text):
        return {
            "intent": "favorite_remove",
            "reason": "用户要求取消收藏项目",
            "full_name": "pallets/click",
            "repo_url": "",
        }

    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeRemoveClassify)
    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "取消收藏 pallets/click"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assert response.json()["data"]["intent"] == "favorite_remove"
    assert client.get("/api/v1/favorites").json()["data"] == []

    sessions = client.get("/api/v1/sessions?limit=100").json()["data"]
    target = next(item for item in sessions if item["id"] == sessionId)
    assert target["task_count"] == 0
    assert target["chat_message_count"] == 4


def test_workbench_chat_attachments_roundtrip(client, keyFactory, monkeypatch):
    from app.sessions.models import TaskRecord

    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]

    async def fakeCreateTask(sid, repoUrl, requirement):
        task = TaskRecord(
            id="task_chat_att",
            session_id=sid,
            trace_id="trc_chat_att",
            repo_url=repoUrl,
            requirement=requirement,
            config_snapshot={},
        )
        await runtime.store.addTask(sid, task)
        return task

    async def fakeClassify(history, text):
        return {
            "intent": "new_task",
            "reason": "带附件的任务",
            "full_name": "",
            "repo_url": "",
        }

    monkeypatch.setattr(runtime.taskManager, "createTask", fakeCreateTask)
    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeClassify)

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={
            "content": "修复 https://github.com/pallets/click 的空输入缺陷",
            "attachments": [
                {"name": "notes.txt", "kind": "text", "size": 12, "text": "补充上下文"},
                {"name": "shot.png", "kind": "image", "size": 8, "data_url": "data:image/png;base64,AA=="},
                {"name": "spec.docx", "kind": "document", "size": 4, "file_base64": "c2VjcmV0"},
            ],
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["user_message"]["attachments"][0]["name"] == "notes.txt"
    assert data["user_message"]["attachments"][0]["kind"] == "text"
    assert "text" not in data["user_message"]["attachments"][0]
    assert data["user_message"]["attachments"][1]["data_url"].startswith("data:image/png;base64,")
    assert data["user_message"]["attachments"][2]["name"] == "spec.docx"
    assert data["user_message"]["attachments"][2]["kind"] == "document"
    assert "file_base64" not in data["user_message"]["attachments"][2]

    listing = client.get(f"/api/v1/sessions/{sessionId}/messages").json()["data"]
    assert listing[0]["attachments"][0]["kind"] == "text"
    assert listing[1]["attachments"] == []

    invalid = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={
            "content": "非法附件",
            "attachments": [{"name": "bad.png", "kind": "image", "size": 8, "data_url": "https://example.com/x.png"}],
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert invalid.status_code == 422
