import pytest

from app.config import AppSettings, SettingsService
from app.core.errors import ApiError
from app.sessions.store import SqliteStore


def makeSettings() -> AppSettings:
    return AppSettings(
        deepseek_api_key="test-key",
        max_retry_rounds=3,
        max_context_files=20,
        clone_timeout_sec=120,
        container_timeout_sec=300,
        task_timeout_sec=900,
    )


def makeStore(tmpPath):
    return SqliteStore(
        tmpPath / "app.db",
        maxTasksPerSession=50,
        maxLogsPerTask=200,
        maxEventsPerTask=200,
    )


async def testUpdateLimitsMergesPartial(tmp_path):
    service = SettingsService(makeSettings(), makeStore(tmp_path))
    updated = await service.updateLimits({"max_retry_rounds": 2})
    assert updated["max_retry_rounds"] == 2
    assert updated["max_context_files"] == 20
    assert service.getSnapshot()["max_retry_rounds"] == 2


async def testUpdateLimitsRejectsTaskTimeoutBelowContainer(tmp_path):
    service = SettingsService(makeSettings(), makeStore(tmp_path))
    with pytest.raises(ApiError) as excInfo:
        await service.updateLimits(
            {"container_timeout_sec": 600, "task_timeout_sec": 300}
        )
    assert excInfo.value.code == "VALIDATION_ERROR"


def testStartupValidationRejectsNonLoopbackHost():
    from app.core.runtime import validateStartup

    settings = makeSettings().model_copy(update={"app_host": "0.0.0.0"})
    with pytest.raises(RuntimeError, match="回环"):
        validateStartup(settings)


def testStartupValidationRejectsMissingApiKey():
    from app.core.runtime import validateStartup

    settings = makeSettings().model_copy(update={"deepseek_api_key": "  "})
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        validateStartup(settings)
