from app.config import AppSettings, SettingsService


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
    try:
        await service.updateLimits({"container_timeout_sec": 600, "task_timeout_sec": 300})
    except Exception as exc:  # ApiError
        assert getattr(exc, "code", "") == "VALIDATION_ERROR"
    else:
        raise AssertionError("应当拒绝 task_timeout_sec < container_timeout_sec")


def testStartupValidationRejectsNonLoopbackHost():
    from app.core.runtime import validateStartup

    settings = makeSettings()
    settings.app_host = "0.0.0.0"
    try:
        validateStartup(settings)
    except RuntimeError as exc:
        assert "回环" in str(exc)
    else:
        raise AssertionError("非回环地址应阻止启动")


def testStartupValidationRejectsMissingApiKey():
    from app.core.runtime import validateStartup

    settings = makeSettings()
    settings.deepseek_api_key = "  "
    try:
        validateStartup(settings)
    except RuntimeError as exc:
        assert "DEEPSEEK_API_KEY" in str(exc)
    else:
        raise AssertionError("缺少 API Key 应阻止启动")
