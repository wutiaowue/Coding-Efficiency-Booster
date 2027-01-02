# 编码提效助手

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-required-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

> 一句话把自然语言需求变成可验证的代码补丁 —— 五个智能体协作的 GitHub 仓库改动工作台。

**编码提效助手** 面向公开 GitHub 仓库，你只需给出仓库地址和一句自然语言需求，系统便会由五个智能体协作完成：

```
克隆仓库 → 任务解析 → 上下文定位 → 生成补丁 → 容器验证 → 语义审查 → 展示 diff
```

补丁不是「看起来对」就算完成：系统会在 Docker 容器内跑真实测试，只有补丁**新引入**的失败才判定为失败，环境原有的失败不会误伤任务结果。

**在线演示**：<http://zhblog.cc.cd/Coding-Efficiency-Booster/>

> 演示站为纯前端静态页面，数据在浏览器内存中模拟，不连接真实仓库与模型。另有 Cloudflare 部署入口 <https://coding.zhproject.cc.cd/>，内容相同。

---

## 目录

- [核心特性](#核心特性)
- [工作原理](#工作原理)
- [快速开始](#快速开始)
- [安装步骤](#安装步骤)
- [配置说明](#配置说明)
- [部署与分发](#部署与分发)
- [使用说明](#使用说明)
- [API 概览](#api-概览)
- [项目结构](#项目结构)
- [测试](#测试)
- [降级与限制](#降级与限制)
- [安全约定](#安全约定)
- [常见问题](#常见问题)
- [贡献指南](#贡献指南)
- [许可证](#许可证)

---

## 核心特性

### 五智能体协作

| 智能体 | 职责 |
|---|---|
| **Orchestrator** | 任务拆解，生成任务卡（目标 / 约束 / 验收建议），编排全流程与重试 |
| **Context Builder** | 按关键词与模型判断定位相关文件，产出带行号与调用关系的上下文包 |
| **Coder** | 基于上下文生成 unified diff，`git apply --recount` 校验后应用 |
| **Verifier** | 在隔离容器内执行基线测试与补丁后测试，对比判定结果 |
| **Reviewer** | 输出语义审查报告：摘要 + 严重度 / 文件 / 行号 / 修改建议 |

### 可信的验证机制

- **容器内真实验证**：Docker 容器安装依赖并运行测试，测试阶段 `network=none` 断网执行。
- **基线对比**：先跑一遍未改动代码的基线测试，只有补丁**新增**的失败才判 `FAIL`；环境自带失败标记 `TODO:DEGRADED` 放行。
- **三态结果**：`PASS` / `FAIL` / `INFRA_ERROR`。基础设施问题不自动重试，避免无意义消耗。
- **失败回传重试**：`FAIL` 时把日志回传给 Coder 重新生成，默认最多 3 轮。

### 多语言支持

按仓库根目录标志性文件自动识别主语言，未命中返回 `UNSUPPORTED_LANGUAGE`：

| 语言 | 标志文件 | 默认镜像 |
|---|---|---|
| Python | `pyproject.toml` / `requirements.txt` / `setup.py` | `python:3.12-slim` |
| JavaScript / TypeScript | `package.json` | `node:20-slim` |
| Go | `go.mod` | `golang:1.22` |
| Java (Maven) | `pom.xml` | `maven:3.9-eclipse-temurin-17` |
| Java (Gradle) | `build.gradle` / `build.gradle.kts` | `gradle:8.10-jdk17` |

新增语言只需实现 `LanguageProfile` 并注册到 `PROFILES`，无需改动编排、事件、diff 与审查链路。

依赖镜像按「语言 + 依赖清单内容」指纹打标签并复用，相同依赖的后续任务跳过构建；结束后按 LRU 只保留最近 4 个镜像。

### 工作台体验

- **对话式交互**：自然语言发起任务，自动路由到「代码修改」或「只读审查」。
- **只读审查模式**：分析类需求跳过补丁生成与容器验证，直接输出审查报告。
- **SSE 实时进度**：阶段事件实时推送，断线可按 `Last-Event-ID` 回放最近 200 条。
- **会话管理**：新建 / 切换 / 搜索 / 置顶 / 重命名 / 删除，草稿按会话隔离保存。
- **任务控制**：停止运行中任务，失败或停止后可重跑。
- **深浅双主题**：日夜开关一键切换，首次访问跟随系统配色，选择本地持久化。

### 辅助能力

- **项目展示**：读取公开仓库元数据并生成中文项目总结，历史记录可回看、收藏、置顶。
- **项目推荐**：基于历史任务的技术栈与领域标签，从 GitHub 匹配相似开源项目。
- **AI 对话面板**：针对选中项目提问，支持划词引用、附件上传与联网搜索。
- **附件解析**：Word / PDF / Excel 经 MinerU 云端解析；Excel 先用 pandas 清洗规范化。
- **语音输入**：本地 sherpa-onnx 离线识别（默认，不消耗 API 额度），或切换阿里云百炼实时 ASR。

---

## 工作原理

```mermaid
flowchart TD
    A[用户提交仓库地址 + 自然语言需求] --> B[克隆仓库]
    B --> C{需求类型判断}
    C -->|代码修改| D[Orchestrator 生成任务卡]
    C -->|只读审查| R[Reviewer 直接审查]
    D --> E[Context Builder 定位相关文件]
    E --> F[构建依赖镜像]
    F --> G[基线测试]
    G --> H[Coder 生成 unified diff]
    H --> I[git apply --recount 校验应用]
    I --> J[容器内跑测试 network=none]
    J --> K{对比基线}
    K -->|仅新增失败| L[FAIL 回传日志重试]
    L --> H
    K -->|无新增失败| M[PASS]
    K -->|Docker/依赖异常| N[INFRA_ERROR 终止]
    M --> O[Reviewer 语义审查]
    O --> P[展示 diff 与审查报告]
    N --> P
    R --> P
```

### 关键设计

- **有效执行时长**：任务超时只计算有效执行时间，镜像构建耗时单独计时，避免首次冷构建被误判超时。
- **上下文窗口**：代码片段截断到代码块闭合处（最多 80 行），按整行截断并标注省略，避免模型把半截方法误判为文件结尾。
- **补丁应用加固**：`git apply` 路径校验覆盖绝对路径、Windows 反斜杠、路径穿越、空路径与 NUL 字符，禁止非法路径写入。
- **单任务并发**：首版同一时间只执行一个任务，并发上限 2 作为后续迭代能力。

---

## 快速开始

```powershell
# 1. 克隆
git clone https://github.com/wutiaowue/Coding-Efficiency-Booster.git
cd Coding-Efficiency-Booster

# 2. 安装依赖
cd backend
uv sync

# 3. 配置
Copy-Item ..\.env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY

# 4. 启动
uv run python -m app
```

浏览器打开 <http://127.0.0.1:8010>，输入仓库地址与需求即可发起第一个任务。

---

## 安装步骤

### 前置条件

| 依赖 | 版本要求 | 说明 |
|---|---|---|
| **Python** | 3.12.x | 推荐用 uv 自动安装 |
| **uv** | 最新版 | 依赖与虚拟环境管理 |
| **Docker Desktop** | `docker ps` 可用 | 验证阶段构建镜像并运行测试容器 |
| **DeepSeek API Key** | — | 写入 `backend/.env`，勿提交 Git |
| **网络** | — | 可访问 GitHub、Docker Hub、PyPI |

### 安装 uv

```powershell
# Windows
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 安装项目依赖

```powershell
cd backend
uv sync                    # 安装运行时依赖
uv sync --group dev        # 同时安装测试依赖
```

`uv sync` 会自动下载 Python 3.12 并创建 `.venv`，无需手动安装解释器。

### 验证 Docker

```powershell
docker ps
```

若命令报错，请先启动 Docker Desktop 并等待其完全就绪。Docker 不可用不会阻止应用启动，但代码修改任务会在验证阶段失败；只读审查任务不受影响。

---

## 配置说明

配置全部通过 `backend/.env` 提供，首次部署从模板复制：

```powershell
Copy-Item .env.example backend/.env
```

### 必填项

```dotenv
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
APP_HOST=127.0.0.1
APP_PORT=8010
```

> `APP_HOST` 仅允许回环地址，配置为非回环地址时启动会失败 —— 首版无账号体系，不对外暴露。

### 常用可选项

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DEEPSEEK_FALLBACK_MODELS` | `deepseek-v4-pro` | 额度用尽时按顺序切换的候选模型 |
| `MAX_RETRY_ROUNDS` | `3` | 验证失败回传重试轮次（1–3） |
| `MAX_CONTEXT_FILES` | `20` | 上下文文件上限（5–50） |
| `CLONE_TIMEOUT_SEC` | `120` | 仓库克隆超时 |
| `CONTAINER_TIMEOUT_SEC` | `300` | 单轮容器执行超时 |
| `TASK_TIMEOUT_SEC` | `900` | 任务总超时（不含镜像构建） |
| `GITHUB_TOKEN` | 空 | Issue/PR 读取用；留空则匿名访问，限 60 次/小时 |

### 页面内可编辑配置

「运行配置」弹窗中可修改重试轮次、上下文文件上限与各项超时。这些值写入本地 SQLite，**重启后保留**；`.env` 只提供初始默认值，修改不影响历史任务（任务创建时会快照当时的配置）。

### 扩展能力配置（可选）

| 能力 | 所需变量 | 说明 |
|---|---|---|
| 联网搜索 | `TAVILY_API_KEY` / `SERPAPI_API_KEY` | 两者都留空则自动跳过联网搜索 |
| 云端语音 | `DASHSCOPE_API_KEY` + `SPEECH_ENGINE=cloud` | 默认走本地离线识别 |
| 文档解析 | `MINERU_TOKEN` | Word / PDF / Excel 附件解析 |
| AI 对话换模型 | `AI_CHAT_PROVIDER=siliconflow` + `SILICONFLOW_API_KEY` | 默认复用 DeepSeek |

完整变量清单见 [`.env.example`](./.env.example)，每项均有注释说明。

---

## 部署与分发

项目提供三种形态：**源码运行**（完整功能）、**Docker 镜像**（完整功能，需挂载 Docker socket）、**静态演示站**（纯前端模拟数据）。

### Docker 镜像

镜像已发布到 GitHub Container Registry，每次推送 `v*` tag 由 [docker-publish.yml](./.github/workflows/docker-publish.yml) 自动构建并打上版本号与 `latest` 标签。

```bash
# 拉取
docker pull ghcr.io/wutiaowue/coding-efficiency-booster:latest

# 运行
docker run -d --name coding-booster \
  -p 127.0.0.1:8010:8010 \
  -e DEEPSEEK_API_KEY=sk-xxx \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v $(pwd)/data:/app/backend/data \
  ghcr.io/wutiaowue/coding-efficiency-booster:latest
```

访问 <http://127.0.0.1:8010>。本项目暂无账号体系，Docker 端口应绑定宿主机回环地址，不应对外暴露；Docker Engine 28.0.0 之前的版本存在[同一二层网络中的其他设备仍可能访问该端口的问题](https://docs.docker.com/engine/network/port-publishing/)，建议升级 Docker 或配置防火墙。

> **必须挂载 `/var/run/docker.sock`**：代码修改任务的验证阶段要在宿主机 Docker 里启动测试容器，未挂载时验证阶段会失败；只读审查任务不依赖 Docker，不受影响。
>
> Windows（Docker Desktop）下该路径同样可用。若 PowerShell 对路径做了转义，改用 `-v //var/run/docker.sock://var/run/docker.sock`。

数据持久化说明：

| 挂载点 | 内容 |
|---|---|
| `/app/backend/data` | SQLite 数据库（会话、任务、日志、收藏、项目总结） |
| `/app/backend/workspaces` | 任务工作目录，建议一并挂载 |

镜像内置 `HEALTHCHECK`，每 30 秒探测 `GET /api/v1/health`。

### 静态演示站

`docs/` 目录是纯前端静态站，用 `docs/js/api.js` 与 `docs/js/demo-runtime.js` 在浏览器内存中模拟全部接口与任务事件，不访问真实仓库、模型与 Docker。可部署到任意静态托管。

当前两个线上入口：

| 托管平台 | 地址 | 部署方式 |
|---|---|---|
| GitHub Pages | <http://zhblog.cc.cd/Coding-Efficiency-Booster/> | 源设为 `main` 分支 `/docs` 目录，推送即自动构建 |
| Cloudflare Workers | <https://coding.zhproject.cc.cd/> | `npx wrangler deploy`，配置见 [wrangler.toml](./wrangler.toml) |

本地预览演示站（任意静态服务器即可）：

```powershell
python -m http.server 18080 --directory docs
```

> 演示站与真实服务的界面完全一致，但数据不持久化：刷新页面即重置为初始种子数据。

### 发布版本

发布流程：

1. 推送 `v*` 形式的 tag（如 `v0.1.1`），[docker-publish.yml](./.github/workflows/docker-publish.yml) 自动构建镜像并推送 `0.1.1` / `0.1` / `latest` 三个标签。
2. 在 GitHub 上基于该 tag 创建 Release，附上源码包与变更说明。

当前版本：[v0.1.0](https://github.com/wutiaowue/Coding-Efficiency-Booster/releases/tag/v0.1.0)（含 `backend` / `frontend` / `demo-site` 三个源码包）。

> `v0.1.0` 的 tag 打在引入 CI 工作流的同一个提交上，因此当时未触发镜像构建，ghcr 上仅有 `latest`。后续版本会正常生成版本号标签。

---

## 使用说明

### 发起任务

1. 在左侧会话面板点击「+ 新建会话」。
2. 在底部输入框用自然语言描述需求，可带 GitHub 仓库链接，例如：
   ```
   修复 https://github.com/pallets/click 的空输入缺陷
   ```
3. 按 `Enter` 发送（`Shift+Enter` / `Ctrl+Enter` 换行）。
4. 系统自动判断任务类型并开始执行，对话区实时展示阶段进度。

### 观察进度

任务气泡中可展开「执行详情」，包含：

- **阶段轨**：克隆 / 解析 / 定位 / 生成 / 验证 / 审查 / 完成，实时状态着色
- **任务卡**：目标、约束、验收建议
- **上下文包**：命中的文件、行号范围与代码片段
- **Diff 预览**：unified diff，增删行高亮
- **验证结果**：`PASS` / `FAIL` / `INFRA_ERROR` 与测试日志
- **审查报告**：按严重度分级的问题列表与修改建议

### 只读审查

分析类需求（如「解释这个项目的架构」「审查这段代码的安全问题」）会自动进入只读审查模式，跳过补丁生成与容器验证，直接输出审查报告。此模式下 Docker 不可用不影响执行。

### 主题切换

右上角日夜开关一键切换浅色 / 深色。首次访问跟随系统配色，之后的选择保存在 `localStorage`（键 `ca-theme`），刷新与重启后保持。

### 快捷键

| 按键 | 行为 |
|---|---|
| `Enter` | 发送消息 / 发起任务 |
| `Shift+Enter` 或 `Ctrl+Enter` | 插入换行 |
| `Esc` | 关闭弹窗 / 菜单 |

---

## API 概览

服务启动后可访问自动生成的交互式文档：

- Swagger UI：<http://127.0.0.1:8010/docs>
- OpenAPI JSON：<http://127.0.0.1:8010/openapi.json>

常用端点：

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/health` | 健康检查 |
| `GET` | `/api/v1/system/status` | Docker / DeepSeek 环境预检 |
| `GET` | `/api/v1/sessions` | 会话列表 |
| `POST` | `/api/v1/sessions` | 新建会话 |
| `GET` | `/api/v1/sessions/{id}` | 会话详情（含任务摘要） |
| `PATCH` | `/api/v1/sessions/{id}` | 更新会话（置顶等） |
| `DELETE` | `/api/v1/sessions/{id}` | 删除会话并清理工作目录 |
| `PUT` | `/api/v1/sessions/{id}/draft` | 保存仓库 / 需求草稿 |
| `GET` | `/api/v1/sessions/{id}/messages` | 工作台对话记录 |
| `POST` | `/api/v1/sessions/{id}/messages` | 发送对话消息（自动路由任务类型） |
| `POST` | `/api/v1/sessions/{id}/tasks` | 在会话内创建任务（需 `Idempotency-Key`） |
| `GET` | `/api/v1/tasks/{id}` | 任务详情 |
| `GET` | `/api/v1/tasks/{id}/events` | SSE 事件流 |
| `POST` | `/api/v1/tasks/{id}/stop` | 停止任务 |
| `POST` | `/api/v1/tasks/{id}/rerun` | 重跑任务 |
| `GET` | `/api/v1/repos/overview` | 仓库概况 + 中文项目总结 |
| `GET` | `/api/v1/repos/preview` | 推荐弹窗用的轻量预览 |
| `GET` | `/api/v1/repos/summaries` | 历史总结列表 |
| `PATCH` | `/api/v1/repos/summaries/{id}` | 置顶 / 取消置顶 |
| `PATCH` | `/api/v1/repos/summaries/{id}/title` | 重命名历史记录 |
| `DELETE` | `/api/v1/repos/summaries/{id}` | 删除历史记录 |
| `GET` | `/api/v1/favorites` | 收藏列表 |
| `POST` | `/api/v1/favorites` | 添加收藏 |
| `DELETE` | `/api/v1/favorites/{id}` | 取消收藏 |
| `GET` | `/api/v1/recommendations` | 基于历史任务的项目推荐 |
| `GET` | `/api/v1/settings` | 读取运行限额 |
| `PATCH` | `/api/v1/settings` | 更新运行限额 |
| `POST` | `/api/v1/ai/chat/stream` | AI 对话（SSE 流式） |
| `GET` | `/api/v1/ai/chat/history` | AI 对话历史 |
| `GET` | `/api/v1/ai/conversations` | AI 会话列表 |
| `POST` | `/api/v1/attachments` | 上传并解析附件 |
| `GET` | `/api/v1/attachments/{id}` | 查询附件解析状态 |
| `POST` | `/api/v1/speech/transcriptions` | 语音转写 |

> 所有写接口强制要求 `Idempotency-Key` 请求头，重复提交返回同一结果。完整契约见 [`docs/design/03.API接口设计.md`](./docs/design/03.API接口设计.md) 与 [`docs/design/openapi.yaml`](./docs/design/openapi.yaml)。

---

## 项目结构

```text
编码提效助手/
├── backend/
│   ├── app/
│   │   ├── api/            # HTTP / SSE 接口
│   │   ├── agents/         # Coder / ContextBuilder / Reviewer / Verifier
│   │   ├── core/           # 任务编排、事件、幂等、异常、日志
│   │   ├── models/         # 请求 / 响应模型
│   │   ├── prompts/        # 提示词模板
│   │   ├── services/       # Git、Docker、LLM、diff、多语言、检索、工作目录
│   │   ├── sessions/       # 会话与任务状态
│   │   ├── config.py       # 配置加载与校验
│   │   └── main.py         # 应用入口（同时挂载 frontend 静态页）
│   ├── tests/              # pytest 测试
│   ├── pyproject.toml
│   └── uv.lock
├── frontend/               # 原生单页前端（无构建链）
│   ├── index.html
│   ├── styles.css
│   ├── js/
│   └── tests/              # node:test 单元测试
├── docs/                   # 在线演示站 + PRD + 设计文档
├── prototype/              # 交互原型（仅参考，不参与运行）
├── docker/                 # 辅助镜像定义（Maven 依赖预热）
├── .github/workflows/
│   ├── docker-publish.yml  # 推送 v* tag 时构建镜像到 ghcr.io
│   └── deploy-demo.yml     # docs/ 变更时部署演示站到 Cloudflare
├── Dockerfile              # 后端 + 前端单进程镜像
├── wrangler.toml           # Cloudflare Workers 静态资源配置
├── .env.example
└── README.md
```

### 数据存储

| 内容 | 位置 | 说明 |
|---|---|---|
| SQLite 数据库 | `backend/data/app.db` | 会话、任务、日志、事件、运行限额（WAL 模式） |
| 任务工作目录 | `backend/workspaces/` | 与会话绑定，会话删除时同步清理 |
| 依赖镜像 | Docker 本地 | 按内容指纹复用，LRU 保留最近 4 个 |
| 主题偏好 | 浏览器 `localStorage` | 键 `ca-theme` |

`backend/data/` 与 `backend/workspaces/` 均已加入 `.gitignore`。

---

## 测试

### 后端

```powershell
cd backend
uv run pytest -q
```

覆盖 API 契约、幂等、会话上限、diff 应用与路径校验、验证基线对比、`INFRA_ERROR`、多语言识别、仓库概况、AI 对话、联网搜索、附件解析、语音转写等。

### 前端

```powershell
node --test frontend/tests/
```

覆盖渲染逻辑、会话列表折叠、置顶与删除、主题切换、布局约束、Markdown 渲染等。

### 手工验证

```powershell
# 健康检查
curl.exe http://127.0.0.1:8010/api/v1/health

# 环境预检（Docker / DeepSeek）
curl.exe http://127.0.0.1:8010/api/v1/system/status
```

预期 `system/status` 返回：

```json
{
  "data": {
    "docker": { "status": "available", "message": null },
    "deepseek": { "status": "configured", "message": null }
  }
}
```

---

## 降级与限制

### 自动降级（均标注 `TODO:DEGRADED`）

- 未探测到测试命令时，降级为 `python -m compileall` 静态检查。
- 关键词未命中且模型未选出文件时返回空上下文，**不编造文件**。
- 基线已有失败、补丁未新增失败时判 `PASS` 并标记降级。
- 模型返回空响应时自动重试一次；项目总结生成失败时降级为元数据拼接的中文摘要。

### 已知限制

- 首版同一时间只执行一个任务。
- 仅支持公开仓库，不做私有仓库鉴权、不提交 PR、不写回远程仓库。
- 测试容器默认以 root 运行，后续可增加非 root 与更多隔离限制。
- 服务重启时仍处于运行中的任务会被标记为失败并写明原因。
- 每会话最多 50 个任务，每任务最多 200 条日志；超限时优先保留当前任务、失败任务与最后一轮验证日志。
- GitHub 直连不稳定的网络环境需自行配置代理或镜像，项目未内置镜像重写。

---

## 安全约定

- `.env` 与 `backend/.env` 已加入 `.gitignore`，**任何密钥不得提交**。
- API 只监听 `127.0.0.1`，首版无账号体系与 RBAC。
- 错误响应不返回堆栈、绝对路径与密钥。
- 仓库代码与上下文视为不可信输入，提示词中明确限制提示注入。
- 补丁写入路径经过严格校验，禁止绝对路径、路径穿越与非法字符。
- 前端 Markdown 渲染采用受控实现，不解析原始 HTML，仅允许 `http/https` 链接，避免 XSS。

---

## 常见问题

<details>
<summary><b>启动报错「APP_HOST 必须为回环地址」</b></summary>

首版不对外暴露服务。请将 `.env` 中的 `APP_HOST` 设为 `127.0.0.1` 或 `localhost`。
</details>

<details>
<summary><b>端口 8010 被占用</b></summary>

修改 `.env` 中的 `APP_PORT`，或终止占用进程：

```powershell
Get-NetTCPConnection -LocalPort 8010 -State Listen | Select-Object OwningProcess
Stop-Process -Id <PID> -Force
```
</details>

<details>
<summary><b>任务在验证阶段失败，提示 Docker 不可用</b></summary>

确认 Docker Desktop 已启动且 `docker ps` 可正常返回。若使用远程 Docker 或 WSL2，请确保 Docker context 配置正确。只读审查任务不受此影响。
</details>

<details>
<summary><b>首次任务卡在「构建依赖镜像」很久</b></summary>

首次构建 `python:3.12-slim` 依赖镜像约需 8 分钟（拉取基础镜像 + 安装依赖），后续同依赖任务走镜像层缓存可缩短至约 40 秒。镜像构建耗时不计入任务超时。
</details>

<details>
<summary><b>克隆仓库失败</b></summary>

部分网络环境下 GitHub 直连不稳定。可配置 Git 镜像前缀或代理。项目未内置镜像重写，需在系统级配置。
</details>

<details>
<summary><b>模型返回空内容导致任务失败</b></summary>

DeepSeek 思考模式偶发返回空 `content`。项目已默认关闭思考模式并加入空响应重试，若仍偶发，可配置 `DEEPSEEK_FALLBACK_MODELS` 启用模型降级。
</details>

<details>
<summary><b>页面空白，只有骨架</b></summary>

多为静态资源缓存导致。强制刷新：`Ctrl + Shift + R`（Windows）/ `Cmd + Shift + R`（macOS）。
</details>

<details>
<summary><b>如何切换到其他编程语言仓库</b></summary>

无需配置，系统按仓库根目录标志性文件自动识别。当前支持 Python、JavaScript/TypeScript、Go、Java（Maven/Gradle），其余返回 `UNSUPPORTED_LANGUAGE`。
</details>

<details>
<summary><b>能否部署到云端</b></summary>

本项目的任务执行依赖本机 Docker 守护进程与本地 SQLite，无法直接运行在无 Docker 的 Serverless 平台。

- **完整功能**：用 Docker 镜像跑在有 Docker 的服务器上，并挂载 `/var/run/docker.sock`（见 [部署与分发](#部署与分发)）。
- **仅演示**：`docs/` 目录是纯前端静态站（模拟数据），可部署到任意静态托管。当前已上线 GitHub Pages 与 Cloudflare Workers 两个入口。
</details>

<details>
<summary><b>Docker 镜像里任务在验证阶段失败</b></summary>

镜像内没有 Docker 守护进程，必须把宿主机 socket 挂载进去：

```bash
-v /var/run/docker.sock:/var/run/docker.sock
```

未挂载时只读审查任务仍可正常执行，代码修改任务会在验证阶段报 Docker 不可用。
</details>

<details>
<summary><b>演示站的数据为什么刷新就没了</b></summary>

演示站用 `docs/js/demo-runtime.js` 在浏览器内存中模拟会话与任务，不写任何持久化存储。刷新页面即回到初始种子数据（1 个会话、2 个已完成任务）。真实服务的会话、任务与收藏写入 SQLite，刷新与重启后均保留。
</details>

---

## 贡献指南

1. Fork 本仓库并创建特性分支：`git checkout -b feature/your-feature`
2. 保持改动聚焦，遵循现有代码风格与命名约定
3. 补充或更新对应测试
4. 提交前本地跑通：

   ```powershell
   cd backend; uv run pytest -q
   node --test frontend/tests/
   ```
5. 提交 PR 并说明改动动机与验证方式

### 提交信息规范

采用约定式提交：`feat:` / `fix:` / `docs:` / `style:` / `refactor:` / `test:` / `chore:`

---

## 许可证

本项目基于 [MIT License](./LICENSE) 开源。

---

## 致谢

- 主题切换的日夜开关实现参考 [shiranzby/bilibili-ai-summary](https://github.com/shiranzby/bilibili-ai-summary)
- 依赖 [FastAPI](https://fastapi.tiangolo.com/)、[Uvicorn](https://www.uvicorn.org/)、[Docker SDK for Python](https://docker-py.readthedocs.io/)、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 等优秀开源项目
