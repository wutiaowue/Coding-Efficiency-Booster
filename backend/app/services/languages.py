"""多语言适配层：语言识别、镜像与 Dockerfile、依赖安装与测试命令。

新增语言只需实现 LanguageProfile 并注册到 PROFILES，不改动编排、事件、
diff 与审查链路（PRD 8.1）。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from app.config import AppSettings


@dataclass(frozen=True)
class TestPlan:
    """一种可执行的测试/静态检查方案。"""

    kind: str
    command: list[str]
    text: str
    # pytest 通过探测镜像内模块决定；其他语言为 None 表示无需探测
    requires: str | None = None
    comparable: bool = False


class LanguageProfile:
    """语言适配基类；子类只声明差异部分。"""

    id: str = ""
    name: str = ""
    # 仓库根目录出现任一标记文件即命中，按 PROFILES 顺序决定优先级
    markers: tuple[str, ...] = ()
    sourceSuffixes: tuple[str, ...] = ()
    testDirs: tuple[str, ...] = ("tests", "test", "__tests__", "src/test")

    def image(self, settings: AppSettings) -> str:
        raise NotImplementedError

    def dockerfile(self, image: str) -> str:
        raise NotImplementedError

    def isTestFile(self, relative: str) -> bool:
        return False

    def dependencyFiles(self, repoDir: Path) -> list[str]:
        """决定依赖安装结果的清单文件；用于给依赖镜像打内容指纹，实现跨任务复用。"""
        return [item for item in self.markers if (repoDir / item).exists()]

    def testCandidates(self, repoDir: Path) -> list[TestPlan]:
        return []

    def staticPlan(self) -> TestPlan:
        raise NotImplementedError

    def detectMarker(self, repoDir: Path) -> str | None:
        for marker in self.markers:
            if (repoDir / marker).exists():
                return marker
        return None


class PythonProfile(LanguageProfile):
    id = "python"
    name = "Python"
    markers = ("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg")
    sourceSuffixes = (".py",)

    def image(self, settings: AppSettings) -> str:
        return settings.image_python

    def dockerfile(self, image: str) -> str:
        return f"""FROM {image}
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \\
 && apt-get install -y --no-install-recommends less \\
 && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY repo/ /workspace/
RUN python -m pip install -U pip setuptools wheel pytest \\
 && if [ -f requirements.txt ]; then pip install -r requirements.txt; fi \\
 && if [ -f requirements-dev.txt ]; then pip install -r requirements-dev.txt; fi \\
 && if [ -f requirements_dev.txt ]; then pip install -r requirements_dev.txt; fi \\
 && if [ -f requirements-test.txt ]; then pip install -r requirements-test.txt; fi \\
 && if [ -f pyproject.toml ] || [ -f setup.py ]; then pip install -e . || pip install .; fi \\
 && if [ -f pyproject.toml ]; then (pip install --group tests || pip install --group test || pip install --group dev || pip install -e ".[test]" || pip install -e ".[tests]" || pip install -e ".[dev]" || true); fi
"""

    def isTestFile(self, relative: str) -> bool:
        name = Path(relative).name
        return (
            name.startswith("test_")
            or name.endswith("_test.py")
            or any(relative.startswith(f"{item}/") or f"/{item}/" in relative for item in self.testDirs)
        )

    def dependencyFiles(self, repoDir: Path) -> list[str]:
        candidates = (
            "requirements.txt",
            "requirements-dev.txt",
            "requirements_dev.txt",
            "requirements-test.txt",
            "pyproject.toml",
            "setup.py",
            "setup.cfg",
            "uv.lock",
            "poetry.lock",
        )
        return [item for item in candidates if (repoDir / item).exists()]

    def testCandidates(self, repoDir: Path) -> list[TestPlan]:
        return [
            TestPlan(
                kind="pytest",
                command=["python", "-m", "pytest", "-q"],
                text="python -m pytest -q",
                requires="pytest",
                comparable=True,
            ),
            TestPlan(
                kind="unittest",
                command=["python", "-m", "unittest", "discover", "-v"],
                text="python -m unittest discover -v",
            ),
        ]

    def staticPlan(self) -> TestPlan:
        return TestPlan(
            kind="static",
            command=["python", "-m", "compileall", "-q", "."],
            text="python -m compileall -q .",
        )


NODE_MODULE_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts")
# 依赖装在镜像内独立目录：验证容器会用宿主仓库覆盖 /workspace，node_modules 留在 /workspace 会被遮蔽
NODE_DEPS_DIR = "/opt/node-deps"


class NodeProfile(LanguageProfile):
    id = "node"
    name = "JavaScript / TypeScript"
    markers = ("package.json",)
    sourceSuffixes = NODE_MODULE_SUFFIXES
    testDirs = ("test", "tests", "__tests__", "spec")

    def image(self, settings: AppSettings) -> str:
        return settings.image_node

    def dockerfile(self, image: str) -> str:
        return f"""FROM {image}
ENV NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false CI=true
WORKDIR /workspace
COPY repo/ /workspace/
RUN if [ -f package-lock.json ]; then npm ci; \\
 elif [ -f pnpm-lock.yaml ]; then corepack enable && pnpm install --frozen-lockfile; \\
 elif [ -f yarn.lock ]; then corepack enable && yarn install --frozen-lockfile; \\
 else npm install; fi \\
 && mkdir -p {NODE_DEPS_DIR} && mv node_modules {NODE_DEPS_DIR}/node_modules
ENV NODE_PATH={NODE_DEPS_DIR}/node_modules
ENV PATH={NODE_DEPS_DIR}/node_modules/.bin:$PATH
WORKDIR /workspace
"""

    def isTestFile(self, relative: str) -> bool:
        name = Path(relative).name
        for suffix in NODE_MODULE_SUFFIXES:
            if not name.endswith(suffix):
                continue
            # 兼容 mocha 约定：根目录 test.js / spec.js，以及 test-*.js、*-test.js、*.test.js
            stem = name[: -len(suffix)]
            if stem in {"test", "tests", "spec"}:
                return True
            if stem.endswith((".test", ".spec", "-test", "-spec", "_test", "_spec")):
                return True
            if stem.startswith(("test-", "test_", "spec-")):
                return True
            break
        return any(relative.startswith(f"{item}/") or f"/{item}/" in relative for item in self.testDirs)

    def dependencyFiles(self, repoDir: Path) -> list[str]:
        candidates = (
            "package.json",
            "package-lock.json",
            "pnpm-lock.yaml",
            "yarn.lock",
            ".npmrc",
        )
        return [item for item in candidates if (repoDir / item).exists()]

    def _packageJson(self, repoDir: Path) -> dict:
        try:
            return json.loads((repoDir / "package.json").read_text(encoding="utf-8", errors="ignore"))
        except (OSError, json.JSONDecodeError):
            return {}

    def testCandidates(self, repoDir: Path) -> list[TestPlan]:
        package = self._packageJson(repoDir)
        scripts = package.get("scripts") if isinstance(package.get("scripts"), dict) else {}
        testScript = str(scripts.get("test") or "").strip()
        # npm init 生成的占位脚本不视为可用测试
        if testScript and "no test specified" not in testScript:
            return [TestPlan(kind="npm-test", command=["npm", "test", "--silent"], text="npm test --silent")]

        devDeps = package.get("devDependencies") if isinstance(package.get("devDependencies"), dict) else {}
        deps = package.get("dependencies") if isinstance(package.get("dependencies"), dict) else {}
        merged = {**deps, **devDeps}
        if "vitest" in merged:
            return [TestPlan(kind="vitest", command=["npx", "vitest", "run"], text="npx vitest run")]
        if "jest" in merged:
            return [TestPlan(kind="jest", command=["npx", "jest", "--ci"], text="npx jest --ci")]
        return []

    def staticPlan(self) -> TestPlan:
        script = (
            "if [ -f tsconfig.json ]; then npx tsc --noEmit; else "
            "for f in $(find . -type f \\( -name '*.js' -o -name '*.mjs' -o -name '*.cjs' \\) "
            "-not -path './node_modules/*' -not -path './.git/*'); do node --check \"$f\" || exit 1; done; fi"
        )
        return TestPlan(kind="static", command=["sh", "-c", script], text="tsc --noEmit / node --check")


class GoProfile(LanguageProfile):
    id = "go"
    name = "Go"
    markers = ("go.mod",)
    sourceSuffixes = (".go",)
    testDirs = ()

    def image(self, settings: AppSettings) -> str:
        return settings.image_go

    def dockerfile(self, image: str) -> str:
        return f"""FROM {image}
ENV GOFLAGS=-mod=mod
WORKDIR /workspace
COPY repo/ /workspace/
RUN go mod download
"""

    def isTestFile(self, relative: str) -> bool:
        return Path(relative).name.endswith("_test.go")

    def dependencyFiles(self, repoDir: Path) -> list[str]:
        return [item for item in ("go.mod", "go.sum") if (repoDir / item).exists()]

    def testCandidates(self, repoDir: Path) -> list[TestPlan]:
        return [TestPlan(kind="go-test", command=["go", "test", "./..."], text="go test ./...")]

    def staticPlan(self) -> TestPlan:
        return TestPlan(kind="static", command=["go", "build", "./..."], text="go build ./...")


class MavenProfile(LanguageProfile):
    id = "java-maven"
    name = "Java (Maven)"
    markers = ("pom.xml",)
    sourceSuffixes = (".java",)
    testDirs = ("src/test",)

    def image(self, settings: AppSettings) -> str:
        return settings.image_java_maven

    def dockerfile(self, image: str) -> str:
        # 测试阶段禁网，构建期必须把编译/测试依赖、插件与 surefire provider 全部拉齐；
        # provider 只在真正执行用例时解析（-DskipTests 不覆盖），因此这里先跑一次 package。
        return f"""FROM {image}
WORKDIR /workspace
COPY repo/ /workspace/
RUN mvn -B -q package || mvn -B -q package || true
"""

    def isTestFile(self, relative: str) -> bool:
        return relative.startswith("src/test/") or "/src/test/" in relative

    def dependencyFiles(self, repoDir: Path) -> list[str]:
        # 多模块工程：所有 pom.xml 都会影响依赖解析结果
        return sorted(
            path.relative_to(repoDir).as_posix()
            for path in repoDir.rglob("pom.xml")
            if ".git" not in path.relative_to(repoDir).parts
        )

    def testCandidates(self, repoDir: Path) -> list[TestPlan]:
        return [TestPlan(kind="maven", command=["mvn", "-B", "test"], text="mvn -B test")]

    def staticPlan(self) -> TestPlan:
        return TestPlan(
            kind="static",
            command=["mvn", "-B", "-q", "-o", "-DskipTests", "compile"],
            text="mvn -B -q -o -DskipTests compile",
        )


class GradleProfile(LanguageProfile):
    id = "java-gradle"
    name = "Java (Gradle)"
    markers = ("build.gradle", "build.gradle.kts")
    sourceSuffixes = (".java",)
    testDirs = ("src/test",)

    def image(self, settings: AppSettings) -> str:
        return settings.image_java_gradle

    def dockerfile(self, image: str) -> str:
        # 测试阶段禁网，构建期需解析测试运行时依赖（JUnit 引擎等）：真实跑一次 test，失败不阻断构建
        return f"""FROM {image}
WORKDIR /workspace
COPY repo/ /workspace/
RUN (if [ -x ./gradlew ]; then ./gradlew --no-daemon test; else gradle --no-daemon test; fi) || true
"""

    def isTestFile(self, relative: str) -> bool:
        return relative.startswith("src/test/") or "/src/test/" in relative

    def dependencyFiles(self, repoDir: Path) -> list[str]:
        candidates = (
            "build.gradle",
            "build.gradle.kts",
            "settings.gradle",
            "settings.gradle.kts",
            "gradle/wrapper/gradle-wrapper.properties",
        )
        return [item for item in candidates if (repoDir / item).exists()]

    def testCandidates(self, repoDir: Path) -> list[TestPlan]:
        if (repoDir / "gradlew").exists():
            return [
                TestPlan(kind="gradle", command=["./gradlew", "test", "--no-daemon"], text="./gradlew test --no-daemon")
            ]
        return [TestPlan(kind="gradle", command=["gradle", "test", "--no-daemon"], text="gradle test --no-daemon")]

    def staticPlan(self) -> TestPlan:
        return TestPlan(
            kind="static",
            command=["gradle", "compileJava", "--no-daemon", "--offline"],
            text="gradle compileJava --no-daemon --offline",
        )


# 顺序即主语言判定优先级（PRD 8.1）
PROFILES: tuple[LanguageProfile, ...] = (
    MavenProfile(),
    GradleProfile(),
    NodeProfile(),
    GoProfile(),
    PythonProfile(),
)

_PROFILES_BY_ID = {profile.id: profile for profile in PROFILES}


def listProfiles() -> tuple[LanguageProfile, ...]:
    return PROFILES


def getProfile(languageId: str | None) -> LanguageProfile | None:
    if not languageId:
        return None
    return _PROFILES_BY_ID.get(languageId)


@dataclass(frozen=True)
class DetectedLanguage:
    profile: LanguageProfile
    marker: str


def detectLanguage(repoDir: Path) -> DetectedLanguage | None:
    """按优先级识别仓库根目录的主语言；未命中返回 None。"""
    for profile in PROFILES:
        marker = profile.detectMarker(repoDir)
        if marker is not None:
            return DetectedLanguage(profile=profile, marker=marker)
    return None


def dependencyImageTag(profile: LanguageProfile, repoDir: Path, dockerfile: str) -> str:
    """依赖镜像标签：由语言、Dockerfile 与依赖清单内容决定，相同依赖直接复用镜像（~/.m2 已预置）。"""
    digest = hashlib.sha256()
    digest.update(profile.id.encode("utf-8"))
    digest.update(dockerfile.encode("utf-8"))
    for relative in profile.dependencyFiles(repoDir):
        digest.update(relative.encode("utf-8"))
        fileDigest = hashlib.sha256((repoDir / relative).read_bytes()).hexdigest()
        digest.update(fileDigest.encode("utf-8"))
    return f"coding-assistant-deps:{profile.id}-{digest.hexdigest()[:12]}"
