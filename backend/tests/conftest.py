import os
import tempfile
import uuid

os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")
os.environ.setdefault("APP_HOST", "127.0.0.1")
# 测试使用独立工作目录，避免启动清理误删正在运行服务的工作副本
os.environ.setdefault("WORKSPACE_ROOT", tempfile.mkdtemp(prefix="ca-test-workspaces-"))

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as testClient:
        yield testClient


@pytest.fixture()
def keyFactory():
    def makeKey() -> str:
        return f"test-{uuid.uuid4().hex}"

    return makeKey
