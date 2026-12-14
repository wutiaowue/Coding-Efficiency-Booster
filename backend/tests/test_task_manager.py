import asyncio

import pytest

from app.core.errors import ApiError
from app.core.task_manager import TaskManager, parseReadOnly
from app.sessions.models import TaskRecord


class FakePreflight:
    def __init__(self, dockerStatus: str, deepseekStatus: str):
        self.dockerStatus = dockerStatus
        self.deepseekStatus = deepseekStatus

    async def check(self):
        return {
            "docker": {"status": self.dockerStatus},
            "deepseek": {"status": self.deepseekStatus},
        }


def makeManager(dockerStatus: str, deepseekStatus: str) -> TaskManager:
    manager = object.__new__(TaskManager)
    manager._preflight = FakePreflight(dockerStatus, deepseekStatus)
    return manager


async def test_docker_unavailable_does_not_block_task_creation():
    await makeManager("unavailable", "configured")._assertModelConfigured()


async def test_missing_deepseek_config_still_blocks_task_creation():
    with pytest.raises(ApiError) as excInfo:
        await makeManager("unavailable", "not_configured")._assertModelConfigured()
    assert excInfo.value.code == "ENVIRONMENT_UNAVAILABLE"


def test_parse_read_only_accepts_only_explicit_true():
    assert parseReadOnly(True) is True
    assert parseReadOnly("true") is True
    assert parseReadOnly(" TRUE ") is True
    assert parseReadOnly("1") is True


def test_parse_read_only_rejects_false_like_values():
    assert parseReadOnly(False) is False
    assert parseReadOnly("false") is False
    assert parseReadOnly("0") is False
    assert parseReadOnly(None) is False
    assert parseReadOnly(1) is False


class _FakeStopStore:
    """模拟 store.requireTask 每次都返回从 SQLite 重建的新 TaskRecord。"""

    def __init__(self, snapshot: TaskRecord) -> None:
        self.snapshot = snapshot

    def requireTask(self, taskId: str) -> TaskRecord:
        return self.snapshot

    def getTask(self, taskId: str) -> TaskRecord:
        return self.snapshot


class _FakeStopDocker:
    async def killTaskContainers(self, containerIds):
        return None


def _makeStopTask(taskId: str) -> TaskRecord:
    return TaskRecord(
        id=taskId,
        session_id="sess_stop_1",
        trace_id="trc_stop_1",
        repo_url="https://github.com/pallets/itsdangerous",
        requirement="只读审查",
        config_snapshot={},
    )


async def test_stop_task_cancels_live_asyncio_task_not_db_copy():
    live = _makeStopTask("task_stop_1")
    snapshot = _makeStopTask("task_stop_1")  # asyncio_task 为 None 的副本
    manager = object.__new__(TaskManager)
    manager._lock = asyncio.Lock()
    manager._store = _FakeStopStore(snapshot)
    manager._docker = _FakeStopDocker()
    manager._activeTasks = {live.id: live}

    started = asyncio.Event()

    async def run():
        started.set()
        await asyncio.sleep(60)

    live.asyncio_task = asyncio.create_task(run())
    await started.wait()

    stopped = await manager.stopTask(live.id)

    assert stopped is live
    assert live.stop_requested is True
    try:
        await live.asyncio_task
    except asyncio.CancelledError:
        pass
    assert live.asyncio_task.cancelled()
    assert snapshot.stop_requested is False
