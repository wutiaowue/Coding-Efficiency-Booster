"""任务工作目录管理：所有路径必须落在工作根目录内。"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import time
from pathlib import Path

from app.core.errors import badRequest

logger = logging.getLogger(__name__)


def _forceRemove(func, path, excInfo) -> None:
    """Windows 下 git 对象可能带只读属性，清理时先解除只读再重试。"""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


class WorkspaceService:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    @property
    def root(self) -> Path:
        return self._root

    def _ensureRoot(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)

    def _safeTaskDir(self, taskId: str) -> Path:
        if not taskId or any(sep in taskId for sep in ("/", "\\", "..")):
            raise badRequest("任务标识不合法")
        self._ensureRoot()
        target = (self._root / taskId).resolve()
        if target != self._root and self._root not in target.parents:
            raise badRequest("任务目录越界")
        return target

    def taskDir(self, taskId: str) -> Path:
        return self._safeTaskDir(taskId)

    def repoDir(self, taskId: str) -> Path:
        return self._safeTaskDir(taskId) / "repo"

    def prepareTaskDir(self, taskId: str) -> Path:
        taskDir = self._safeTaskDir(taskId)
        taskDir.mkdir(parents=True, exist_ok=True)
        return taskDir

    def cleanupTask(self, taskId: str) -> None:
        taskDir = self._safeTaskDir(taskId)
        if not taskDir.exists():
            return
        for attempt in range(4):
            try:
                shutil.rmtree(taskDir, onerror=_forceRemove)
            except FileNotFoundError:
                return
            except OSError:
                pass
            if not taskDir.exists():
                return
            time.sleep(0.5)
        logger.warning("任务工作目录清理失败：%s", taskDir.name)

    def cleanupTasks(self, taskIds: list[str]) -> None:
        for taskId in taskIds:
            self.cleanupTask(taskId)

    def cleanupAll(self) -> None:
        """服务启动时清理上次进程残留的任务工作目录。"""
        if not self._root.exists():
            return
        for child in self._root.iterdir():
            if child.is_dir():
                try:
                    shutil.rmtree(child, onerror=_forceRemove)
                except OSError:
                    logger.warning("启动清理残留目录失败：%s", child.name)
