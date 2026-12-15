import os
import tempfile
import uuid
from pathlib import Path

os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")
os.environ.setdefault("APP_HOST", "127.0.0.1")
# 测试不调用真实摘要模型；需要时在用例中替换 SummaryClient.completeJson
os.environ.setdefault("SILICONFLOW_API_KEY", "")
# 测试不调用真实百炼模型与语音转写；未配置时按未配置分支断言
os.environ.setdefault("DASHSCOPE_API_KEY", "")
# 测试不调用真实 MinerU 云端解析；需要时在用例中替换 MinerUClient.parse
os.environ.setdefault("MINERU_TOKEN", "")
# 测试不调用真实联网搜索；需要时在用例中替换 WebSearchService
os.environ.setdefault("TAVILY_API_KEY", "")
os.environ.setdefault("SERPAPI_API_KEY", "")
# 测试使用独立工作目录，避免启动清理误删正在运行服务的工作副本
os.environ.setdefault("WORKSPACE_ROOT", tempfile.mkdtemp(prefix="ca-test-workspaces-"))

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    # 每个用例独立数据库文件，避免用例间数据互相污染
    os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="ca-test-db-")) / "app.db")
    with TestClient(app) as testClient:
        yield testClient


@pytest.fixture()
def keyFactory():
    def makeKey() -> str:
        return f"test-{uuid.uuid4().hex}"

    return makeKey
