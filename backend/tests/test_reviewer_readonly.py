import pytest

from app.agents.reviewer import ReviewerAgent
from app.core.errors import StageFailure
from app.sessions.models import TaskRecord


class FakeLlm:
    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    async def completeJson(self, system, prompt, maxTokens=2500):
        self.prompts.append(prompt)
        return self.payload


def makeTask(context=None) -> TaskRecord:
    return TaskRecord(
        id="task_review",
        session_id="sess_review",
        trace_id="trc_review",
        repo_url="https://github.com/example/repo",
        requirement="审查这个项目，检查代码有无 bug",
        config_snapshot={
            "max_retry_rounds": 3,
            "max_context_files": 20,
            "clone_timeout_sec": 120,
            "container_timeout_sec": 300,
            "task_timeout_sec": 900,
        },
        context=context,
    )


def makeContext():
    return {
        "files": [
            {
                "path": "app/service.py",
                "ranges": "L1-L20",
                "role": "source",
                "snippet": "1: def run():\n2:     return None\n",
            }
        ],
        "call_graph": "",
        "test_files": [],
        "git_log": None,
    }


async def test_readonly_review_returns_report():
    llm = FakeLlm(
        {
            "summary": "发现一个空值处理问题",
            "issues": [
                {
                    "severity": "medium",
                    "file": "app/service.py",
                    "line": 2,
                    "message": "run 可能返回 None",
                    "suggestion": "补充空值处理",
                }
            ],
        }
    )
    agent = ReviewerAgent(llm)
    task = makeTask(makeContext())

    review = await agent.reviewReadOnly(task)

    assert review["summary"] == "发现一个空值处理问题"
    assert review["issues"][0]["file"] == "app/service.py"
    assert "只读代码审查任务" in llm.prompts[0]
    assert "app/service.py" in llm.prompts[0]


async def test_readonly_review_requires_context():
    agent = ReviewerAgent(FakeLlm({"summary": "", "issues": []}))
    with pytest.raises(StageFailure):
        await agent.reviewReadOnly(makeTask(None))
