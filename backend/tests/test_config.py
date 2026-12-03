import pytest

from app.config import AppSettings, SettingsService
from app.core.errors import ApiError


def makeSettings() -> AppSettings:
    return AppSettings(
        deepseek_api_key="test-key",
        max_retry_rounds=3,
        max_context_files=20,
        clone_timeout_sec=120,
        container_timeout_sec=300,
        task_timeout_sec=900,
    )


async def testUpdateLimitsMergesPartial():
    service = SettingsService(makeSettings())
    updated = await service.updateLimits({"max_retry_rounds": 2})
    assert updated["max_retry_rounds"] == 2
    assert updated["max_context_files"] == 20
    assert service.getSnapshot()["max_retry_rounds"] == 2


async def testUpdateLimitsRejectsTaskTimeoutBelowContainer():
    service = SettingsService(makeSettings())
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
