import subprocess

import pytest

from app.services.diff import checkAndApplyPatch, normalizeHunks

VALID_DIFF = """diff --git a/example.py b/example.py
--- a/example.py
+++ b/example.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
"""


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )


@pytest.fixture()
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    (path / "example.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    _git(path, "init")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "tester")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "init")
    return path


async def test_apply_valid_patch(repo):
    ok, error = await checkAndApplyPatch(repo, VALID_DIFF)
    assert ok, error
    assert "return a + b" in (repo / "example.py").read_text(encoding="utf-8")


async def test_apply_patch_with_incorrect_hunk_counts(repo):
    # LLM 常把 hunk 行数写错，归一化后应能应用
    miscounted = VALID_DIFF.replace("@@ -1,2 +1,2 @@", "@@ -1,3 +1,5 @@")
    ok, error = await checkAndApplyPatch(repo, miscounted)
    assert ok, error
    assert "return a + b" in (repo / "example.py").read_text(encoding="utf-8")


def test_normalize_hunks_recalcs_counts():
    raw = "--- a/a.py\n+++ b/a.py\n@@ -7,1 +7,1 @@\n ctx\n-old\n+new\n"
    assert "@@ -7,2 +7,2 @@" in normalizeHunks(raw)


async def test_apply_multi_file_patch_with_miscounted_headers(tmp_path):
    repo = tmp_path / "multi"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    (repo / "b.py").write_text("p = 1\nq = 2\nr = 3\n", encoding="utf-8")
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "tester")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    multiFile = """--- a/a.py
+++ b/a.py
@@ -1,9 +1,9 @@
 x = 1
-y = 2
+y = 22
 z = 3
--- a/b.py
+++ b/b.py
@@ -2,2 +2,3 @@
 q = 2
+s = 4
 r = 3
"""
    ok, error = await checkAndApplyPatch(repo, multiFile)
    assert ok, error
    assert "y = 22" in (repo / "a.py").read_text(encoding="utf-8")
    assert "s = 4" in (repo / "b.py").read_text(encoding="utf-8")


async def test_reject_patch_with_wrong_context(repo):
    badDiff = VALID_DIFF.replace("-    return a - b", "-    return a * b")
    ok, error = await checkAndApplyPatch(repo, badDiff)
    assert not ok
    assert error


async def test_reject_path_traversal(repo):
    badDiff = "--- a/../secret.py\n+++ b/../secret.py\n@@ -1 +1 @@\n-a\n+b\n"
    ok, error = await checkAndApplyPatch(repo, badDiff)
    assert not ok
    assert "路径" in error


async def test_reject_new_file_that_already_exists(repo):
    collisionDiff = """diff --git a/example.py b/example.py
new file mode 100644
--- /dev/null
+++ b/example.py
@@ -0,0 +1,2 @@
+def add(a, b):
+    return a + b
"""
    ok, error = await checkAndApplyPatch(repo, collisionDiff)
    assert not ok
    assert "已存在" in error
    assert "example.py" in error


async def test_apply_genuine_new_file(repo):
    newFileDiff = """diff --git a/new_test.py b/new_test.py
new file mode 100644
--- /dev/null
+++ b/new_test.py
@@ -0,0 +1,2 @@
+def test_ok():
+    assert True
"""
    ok, error = await checkAndApplyPatch(repo, newFileDiff)
    assert ok, error
    assert (repo / "new_test.py").exists()


async def test_reject_miscounted_hunk_with_wrong_context(repo):
    badDiff = VALID_DIFF.replace("@@ -1,2 +1,2 @@", "@@ -1,9 +1,9 @@").replace(
        " def add(a, b):", " def subtract(a, b):"
    )
    ok, error = await checkAndApplyPatch(repo, badDiff)
    assert not ok
    assert error


async def test_reject_absolute_path(repo):
    badDiff = "--- /etc/passwd\n+++ /etc/passwd\n@@ -1 +1 @@\n-a\n+b\n"
    ok, error = await checkAndApplyPatch(repo, badDiff)
    assert not ok
    assert "绝对路径" in error


async def test_reject_backslash_traversal(repo):
    badDiff = "--- a/..\\secret.py\n+++ b/..\\secret.py\n@@ -1 +1 @@\n-a\n+b\n"
    ok, error = await checkAndApplyPatch(repo, badDiff)
    assert not ok
    assert "路径越界" in error


async def test_reject_incomplete_diff(repo):
    badDiff = "--- a/example.py\n@@ -1 +1 @@\n-a\n+b\n"
    ok, error = await checkAndApplyPatch(repo, badDiff)
    assert not ok
    assert error
