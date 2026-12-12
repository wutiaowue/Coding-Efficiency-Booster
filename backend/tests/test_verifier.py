from pathlib import Path

from app.agents.verifier import VerifierAgent
from app.config import AppSettings
from app.services.docker import DockerInfraError
from app.sessions.models import TaskRecord


def result(exitCode: int, stdout: str = "", stderr: str = "") -> dict:
    return {
        "exit_code": exitCode,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": 12,
    }


class FakeDocker:
    def __init__(self, results=None, hasPytest=True, failBuild=False, imageExists=False):
        self.results = list(results or [])
        self._hasPytest = hasPytest
        self.failBuild = failBuild
        self.imageExists = imageExists
        self.commands = []

    async def ensureDepsImage(self, tag, repoDir, timeoutSec, dockerfile):
        self.tag = tag
        self.dockerfile = dockerfile
        if self.imageExists:
            return tag, True
        if self.failBuild:
            raise DockerInfraError("依赖镜像构建失败", "pip install failed")
        return tag, False

    async def pruneDepsImages(self, keep=4):
        return []

    async def hasPytest(self, imageTag):
        return self._hasPytest

    async def runCommand(self, imageTag, command, repoDir, timeoutSec, onContainer=None):
        self.commands.append(command)
        if not self.results:
            raise AssertionError("FakeDocker 没有更多预设结果")
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def makeTask(language: str | None = "python") -> TaskRecord:
    return TaskRecord(
        id="task_test",
        session_id="sess_test",
        trace_id="trc_test",
        repo_url="https://github.com/pallets/click",
        requirement="修复空输入缺陷",
        config_snapshot={
            "max_retry_rounds": 3,
            "max_context_files": 20,
            "clone_timeout_sec": 120,
            "container_timeout_sec": 60,
            "task_timeout_sec": 900,
        },
        language=language,
    )


def makeSettings() -> AppSettings:
    return AppSettings(
        deepseek_api_key="test-key",
        container_timeout_sec=60,
        task_timeout_sec=900,
    )


def makeTestFile(tmp_path: Path) -> None:
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")


async def test_baseline_and_patch_pass(tmp_path: Path):
    makeTestFile(tmp_path)
    docker = FakeDocker([result(0), result(0)])
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    prepared = await agent.prepare(task, tmp_path, lambda level, message: None)
    assert prepared["status"] == "PASS"
    verification = await agent.verify(task, tmp_path, 1, lambda level, message: None)
    assert verification["status"] == "PASS"
    assert verification["degraded"] is False
    assert verification["cmd"] == "python -m pytest -q"
    assert len(docker.commands) == 2
    assert all(command == ["python", "-m", "pytest", "-q"] for command in docker.commands)


async def test_new_failure_causes_fail(tmp_path: Path):
    makeTestFile(tmp_path)
    docker = FakeDocker([result(0), result(1, "FAILED tests/test_new.py::test_bad - assert\n")])
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    await agent.prepare(task, tmp_path, lambda level, message: None)
    verification = await agent.verify(task, tmp_path, 1, lambda level, message: None)
    assert verification["status"] == "FAIL"
    assert len(docker.commands) == 2


async def test_baseline_env_failure_without_new_failure_passes_degraded(tmp_path: Path):
    makeTestFile(tmp_path)
    failedOutput = "FAILED tests/test_pager.py::test_pager - missing less\n"
    docker = FakeDocker([result(1, failedOutput), result(1, failedOutput)])
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    prepared = await agent.prepare(task, tmp_path, lambda level, message: None)
    assert prepared["status"] == "FAIL"
    assert task.baseline_failures == {"tests/test_pager.py::test_pager"}

    logs = []
    verification = await agent.verify(
        task, tmp_path, 1, lambda level, message: logs.append(message)
    )
    assert verification["status"] == "PASS"
    assert verification["degraded"] is True
    assert any("未引入新失败" in message for message in logs)
    assert len(docker.commands) == 2


async def test_baseline_env_failure_with_new_failure_fails(tmp_path: Path):
    makeTestFile(tmp_path)
    baselineOutput = "FAILED tests/test_pager.py::test_pager - missing less\n"
    patchedOutput = baselineOutput + "FAILED tests/test_new.py::test_bad - assert\n"
    docker = FakeDocker([result(1, baselineOutput), result(1, patchedOutput)])
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    await agent.prepare(task, tmp_path, lambda level, message: None)
    verification = await agent.verify(task, tmp_path, 1, lambda level, message: None)
    assert verification["status"] == "FAIL"
    assert len(docker.commands) == 2


async def test_infra_error_from_baseline(tmp_path: Path):
    makeTestFile(tmp_path)
    docker = FakeDocker([DockerInfraError("容器执行超时或中断（60s）")])
    agent = VerifierAgent(docker, makeSettings())
    prepared = await agent.prepare(makeTask(), tmp_path, lambda level, message: None)
    assert prepared["status"] == "INFRA_ERROR"
    assert len(docker.commands) == 1


async def test_infra_error_from_build(tmp_path: Path):
    docker = FakeDocker(failBuild=True)
    agent = VerifierAgent(docker, makeSettings())
    prepared = await agent.prepare(makeTask(), tmp_path, lambda level, message: None)
    assert prepared["status"] == "INFRA_ERROR"
    assert len(docker.commands) == 0


async def test_static_check_degraded_without_tests(tmp_path: Path):
    (tmp_path / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    docker = FakeDocker([result(0)])
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    prepareLogs = []
    prepared = await agent.prepare(
        task, tmp_path, lambda level, message: prepareLogs.append(message)
    )
    assert prepared["degraded"] is True
    logs = []
    verification = await agent.verify(
        task, tmp_path, 1, lambda level, message: logs.append(message)
    )
    assert verification["status"] == "PASS"
    assert verification["degraded"] is True
    assert docker.commands[0][:3] == ["python", "-m", "compileall"]
    assert any("TODO:DEGRADED" in message for message in prepareLogs)


async def test_baseline_collection_error_is_not_suppressed(tmp_path: Path):
    makeTestFile(tmp_path)
    errorOutput = "ERROR tests/test_sample.py - ModuleNotFoundError: No module named 'freezegun'\n"
    docker = FakeDocker([result(2, errorOutput), result(2, errorOutput)])
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    prepared = await agent.prepare(task, tmp_path, lambda level, message: None)
    assert prepared["status"] == "FAIL"
    assert task.baseline_comparable is False

    verification = await agent.verify(task, tmp_path, 1, lambda level, message: None)
    assert verification["status"] == "FAIL"
    assert len(docker.commands) == 2


async def test_unittest_failure_is_not_baseline_suppressed(tmp_path: Path):
    makeTestFile(tmp_path)
    output = "FAIL: test_ok (tests.test_sample)\n"
    docker = FakeDocker([result(1, output), result(1, output)], hasPytest=False)
    agent = VerifierAgent(docker, makeSettings())
    task = makeTask()

    await agent.prepare(task, tmp_path, lambda level, message: None)
    verification = await agent.verify(task, tmp_path, 1, lambda level, message: None)
    assert verification["status"] == "FAIL"
    assert task.test_kind == "unittest"
    assert len(docker.commands) == 2
