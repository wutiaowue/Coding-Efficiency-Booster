from app.services.diff import extractDiff, parseDiffFiles, validateDiffPaths


SAMPLE_DIFF = """diff --git a/example.py b/example.py
index 1111111..2222222 100644
--- a/example.py
+++ b/example.py
@@ -1,4 +1,5 @@
 def add(a, b):
-    return a - b
+    if a is None:
+        return b
+    return a + b
 
"""


def test_extractDiffFromFencedBlock():
    text = "说明文字\n```diff\n" + SAMPLE_DIFF + "```\n结束"
    assert extractDiff(text).startswith("diff --git")


def test_parseDiffFiles():
    files = parseDiffFiles(SAMPLE_DIFF)
    assert files == [{"path": "example.py", "additions": 3, "deletions": 1}]


def test_validateDiffPathsRejectsTraversal():
    unsafe = "--- a/../secret.py\n+++ b/../secret.py\n"
    problems = validateDiffPaths(unsafe)
    assert problems


def test_validateDiffPathsAllowsNormal():
    assert validateDiffPaths(SAMPLE_DIFF) == []
