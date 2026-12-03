from pathlib import Path

from app.agents.verifier import VerifierAgent
from app.config import AppSettings
from app.services.docker import DockerInfraError
from app.sessions.models import TaskRecord


class FakeDocker:
    def __init__(self, exitCode=0, hasPytest=True, failBuild=False, runError=None):
        self.exitCode = exitCode
        self._hasPytest = hasPytest
        self.failBuild = failBuild
        self.runError = runError
        self.commands = []

    async def buildDepsImage(self, taskId, repoDir, timeoutSec):
        if self.failBuild:
            raise DockerInfraError("依赖镜像构建失败", "pip install failed")
        return f"fake:{taskId}"

    async def hasPytest(self, imageTag):
        return self._hasPytest

    async def runCommand(self, imageTag, command, repoDir, timeoutSec, onContainer=None):
        self.commands.append(command)
        if self.runError:
            raise self.runError
        return {
            "exit_code": self.exitCode,
            "stdout": "STDOUT",
            "stderr": "STDERR" if self.exitCode else "",
            "duration_ms": 12,
        }


def makeTask() -> TaskRecord:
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
    )


def makeSettings() -> AppSettings:
    return AppSettings(
        deepseek_api_key="test-key",
        container_timeout_sec=60,
        task_timeout_sec=900,
    )


async def test_pytest_pass(tmp_path: Path):
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    agent = VerifierAgent(FakeDocker(exitCode=0), makeSettings())
    logs = []
    result = await agent.verify(makeTask(), tmp_path, 1, lambda level, message: logs.append(message))
    assert result["status"] == "PASS"
    assert result["degraded"] is False
    assert result["cmd"] == "python -m pytest -q"


async def test_pytest_fail(tmp_path: Path):
    (tmp_path / "test_sample.py").write_text("def test_bad():\n    assert False\n", encoding="utf-8")
    agent = VerifierAgent(FakeDocker(exitCode=1), makeSettings())
    result = await agent.verify(makeTask(), tmp_path, 1, lambda level, message: None)
    assert result["status"] == "FAIL"
    assert "STDERR" in result["stderr"]


async def test_infra_error_from_container(tmp_path: Path):
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    docker = FakeDocker(runError=DockerInfraError("容器执行超时或中断（60s）"))
    agent = VerifierAgent(docker, makeSettings())
    result = await agent.verify(makeTask(), tmp_path, 2, lambda level, message: None)
    assert result["status"] == "INFRA_ERROR"
    assert result["round"] == 2


async def test_infra_error_from_build(tmp_path: Path):
    agent = VerifierAgent(FakeDocker(failBuild=True), makeSettings())
    result = await agent.verify(makeTask(), tmp_path, 1, lambda level, message: None)
    assert result["status"] == "INFRA_ERROR"


async def test_static_check_degraded_without_tests(tmp_path: Path):
    (tmp_path / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    docker = FakeDocker(exitCode=0)
    agent = VerifierAgent(docker, makeSettings())
    logs = []
    result = await agent.verify(makeTask(), tmp_path, 1, lambda level, message: logs.append(message))
    assert result["status"] == "PASS"
    assert result["degraded"] is True
    assert docker.commands[0][:3] == ["python", "-m", "compileall"]
    assert any("TODO:DEGRADED" in message for message in logs)
