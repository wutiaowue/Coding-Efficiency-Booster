import pytest

from app.core.errors import ApiError
from app.core.task_manager import TaskManager, parseReadOnly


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
