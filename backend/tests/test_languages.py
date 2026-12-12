import asyncio
import json
from pathlib import Path

from app.agents.context_builder import ContextBuilderAgent
from app.config import AppSettings
from app.services.languages import (
    dependencyImageTag,
    detectLanguage,
    getProfile,
    listProfiles,
)
from app.services.search import buildContextFiles, iterSourceFiles


def makeSettings(**overrides) -> AppSettings:
    return AppSettings(deepseek_api_key="test-key", **overrides)


def test_detect_python(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    detected = detectLanguage(tmp_path)
    assert detected is not None
    assert detected.profile.id == "python"
    assert detected.marker == "pyproject.toml"


def test_detect_node_go_java(tmp_path: Path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert detectLanguage(tmp_path).profile.id == "node"

    plain = tmp_path / "go"
    plain.mkdir()
    (plain / "go.mod").write_text("module x\n", encoding="utf-8")
    assert detectLanguage(plain).profile.id == "go"

    java = tmp_path / "java"
    java.mkdir()
    (java / "pom.xml").write_text("<project/>", encoding="utf-8")
    assert detectLanguage(java).profile.id == "java-maven"


def test_language_priority_follows_prd_order(tmp_path: Path):
    (tmp_path / "pom.xml").write_text("<project/>", encoding="utf-8")
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
    assert detectLanguage(tmp_path).profile.id == "java-maven"


def test_unsupported_repository_returns_none(tmp_path: Path):
    (tmp_path / "README.md").write_text("# demo\n", encoding="utf-8")
    assert detectLanguage(tmp_path) is None


def test_images_are_configurable():
    settings = makeSettings(image_go="golang:1.23", image_node="node:22-slim")
    assert getProfile("go").image(settings) == "golang:1.23"
    assert getProfile("node").image(settings) == "node:22-slim"
    assert getProfile("python").image(makeSettings()) == "python:3.12-slim"


def test_dockerfile_uses_profile_image():
    settings = makeSettings()
    for profile in listProfiles():
        image = profile.image(settings)
        assert f"FROM {image}" in profile.dockerfile(image)


def test_node_dockerfile_relocates_dependencies():
    # 验证容器挂载宿主仓库覆盖 /workspace，依赖必须放在镜像内独立目录
    text = getProfile("node").dockerfile("node:20-slim")
    assert "mv node_modules /opt/node-deps/node_modules" in text
    assert "NODE_PATH=/opt/node-deps/node_modules" in text
    assert "/opt/node-deps/node_modules/.bin" in text


def test_java_dockerfiles_prefetch_test_runtime_dependencies():
    # 测试阶段禁网：构建期必须真实执行测试，否则 surefire provider / JUnit 引擎不会被缓存
    assert "mvn -B -q package" in getProfile("java-maven").dockerfile("maven:test")
    assert "--no-daemon test" in getProfile("java-gradle").dockerfile("gradle:test")

def test_node_test_plan_prefers_npm_script(tmp_path: Path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": "mocha"}}), encoding="utf-8"
    )
    plans = getProfile("node").testCandidates(tmp_path)
    assert plans[0].command[:2] == ["npm", "test"]


def test_node_test_plan_falls_back_to_vitest(tmp_path: Path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}, "devDependencies": {"vitest": "^2.0.0"}}),
        encoding="utf-8",
    )
    plans = getProfile("node").testCandidates(tmp_path)
    assert plans[0].kind == "vitest"


def test_go_and_java_test_commands(tmp_path: Path):
    assert getProfile("go").testCandidates(tmp_path)[0].command == ["go", "test", "./..."]
    (tmp_path / "pom.xml").write_text("<project/>", encoding="utf-8")
    assert getProfile("java-maven").testCandidates(tmp_path)[0].command == ["mvn", "-B", "test"]

    (tmp_path / "build.gradle").write_text("plugins {}\n", encoding="utf-8")
    (tmp_path / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
    assert getProfile("java-gradle").testCandidates(tmp_path)[0].command[:2] == ["./gradlew", "test"]


def test_test_file_detection_per_language():
    assert getProfile("python").isTestFile("tests/test_core.py")
    assert getProfile("node").isTestFile("src/core.test.ts")
    assert getProfile("go").isTestFile("pkg/core_test.go")
    assert getProfile("java-maven").isTestFile("src/test/java/AppTest.java")
    assert not getProfile("go").isTestFile("pkg/core.go")


def test_node_root_test_file_conventions():
    profile = getProfile("node")
    assert profile.isTestFile("test.js")
    assert profile.isTestFile("tests.js")
    assert profile.isTestFile("spec.js")
    assert profile.isTestFile("test-utils.ts")
    assert profile.isTestFile("is-number-test.js")
    assert profile.isTestFile("test/core.js")
    assert not profile.isTestFile("index.js")
    assert not profile.isTestFile("testimonial.js")


def test_context_snippet_covers_small_file_without_keyword(tmp_path: Path):
    lines = [f"const value{i} = {i};" for i in range(1, 121)]
    (tmp_path / "index.js").write_text("\n".join(lines) + "\n", encoding="utf-8")

    files, _ = buildContextFiles(tmp_path, ["index.js"], {"notmatched"}, getProfile("node"))

    assert files[0]["ranges"] == "L1-L120"
    assert "const value120 = 120;" in files[0]["snippet"]


def test_context_window_extends_to_block_end(tmp_path: Path):
    body = ["public class Demo {"] + [f"    // filler {i}" for i in range(60)]
    body += [
        "    void target() {",
        '        String value = "parseThing";',
        "    }",
        "",
        "    void other() {",
        "    }",
        "}",
    ]
    (tmp_path / "Demo.java").write_text("\n".join(body) + "\n", encoding="utf-8")

    files, _ = buildContextFiles(
        tmp_path, ["Demo.java"], {"parsething"}, getProfile("java-maven")
    )
    snippet = files[0]["snippet"]
    after = snippet.split('String value = "parseThing";', 1)[1].split("| ...", 1)[0]
    # 窗口尾部必须补到方法闭合行，避免模型把半截方法当成文件结尾
    assert "|     }" in after


def test_context_prefers_related_test_files(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "src" / "core.js").write_text(
        "function parseThing() {}\nmodule.exports = parseThing;\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "core.test.js").write_text(
        "const parseThing = require('../src/core');\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "other.test.js").write_text("// other\n", encoding="utf-8")

    class _NoLlm:
        async def completeText(self, *args, **kwargs):
            raise AssertionError("关键词命中时应直接选出文件，不调用模型")

        async def completeJson(self, *args, **kwargs):
            raise AssertionError("关键词命中时应直接选出文件，不调用模型")

    pack, _ = asyncio.run(
        ContextBuilderAgent(_NoLlm()).build(
            tmp_path, "parseThing 增加非空校验", "", 3, getProfile("node")
        )
    )
    paths = [item["path"] for item in pack["files"]]
    assert paths[0] == "src/core.js"
    # 同名测试必须紧跟被测源码：上下文按字符预算从头截断，排在最后会被整体截掉
    assert paths[1] == "tests/core.test.js"
    assert paths[2] == "tests/other.test.js"


def test_context_reserves_slot_for_related_test_file(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    for name in ("alpha", "beta", "gamma"):
        (tmp_path / "src" / f"{name}.js").write_text(
            f"// {name} helper parseThing\nmodule.exports = 1;\n", encoding="utf-8"
        )
    (tmp_path / "tests" / "alpha.test.js").write_text(
        "const alpha = require('../src/alpha');\n", encoding="utf-8"
    )

    class _NoLlm:
        async def completeText(self, *args, **kwargs):
            raise AssertionError("关键词命中时应直接选出文件，不调用模型")

        async def completeJson(self, *args, **kwargs):
            raise AssertionError("关键词命中时应直接选出文件，不调用模型")

    pack, _ = asyncio.run(
        ContextBuilderAgent(_NoLlm()).build(
            tmp_path, "parseThing 增加校验", "", 2, getProfile("node")
        )
    )
    paths = [item["path"] for item in pack["files"]]
    assert len(paths) <= 2
    assert "tests/alpha.test.js" in paths


def test_dependency_image_tag_reuses_and_invalidates(tmp_path: Path):
    profile = getProfile("java-maven")
    (tmp_path / "pom.xml").write_text("<project/>", encoding="utf-8")
    dockerfile = profile.dockerfile("maven:3.9-eclipse-temurin-17")

    first = dependencyImageTag(profile, tmp_path, dockerfile)
    assert first.startswith("coding-assistant-deps:java-maven-")
    assert dependencyImageTag(profile, tmp_path, dockerfile) == first

    (tmp_path / "pom.xml").write_text("<project><dependencies/></project>", encoding="utf-8")
    assert dependencyImageTag(profile, tmp_path, dockerfile) != first

    (tmp_path / "pom.xml").write_text("<project/>", encoding="utf-8")
    otherImage = profile.dockerfile("maven:3.9-eclipse-temurin-21")
    assert dependencyImageTag(profile, tmp_path, otherImage) != first


def test_iter_source_files_skips_dependencies(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.ts").write_text("export const a = 1;\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("module.exports = 1;\n", encoding="utf-8")

    files = iterSourceFiles(tmp_path, getProfile("node").sourceSuffixes)
    assert files == ["src/index.ts"]
