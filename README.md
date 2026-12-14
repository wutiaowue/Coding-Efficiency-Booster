# 编码提效助手

面向公开 GitHub 仓库（Python / JavaScript / TypeScript / Go / Java）的研发提效工具。用户提交仓库地址与一句自然语言需求，系统由五个智能体协作完成：

`克隆仓库 → 任务解析 → 上下文定位 → 生成补丁 → 容器验证 → 语义审查 → 展示 diff`

首版为本地单进程应用：前端静态单页由 FastAPI 同源托管，会话、任务、日志、事件与运行限额写入本地 SQLite（默认 `backend/data/app.db`），服务重启后数据仍在，不依赖 Redis 或消息队列。

## 在线交互演示

<https://wutiaowue.github.io/Coding-Efficiency-Booster/>

该页面托管在 GitHub Pages，复用本项目的前端界面，用浏览器内存中的模拟数据演示完整链路（克隆 → 解析 → 定位 → 生成补丁 → 容器验证 → 语义审查）。它不连接真实仓库、DeepSeek 与 Docker，刷新后回到内置的示例任务；真实功能需按下方步骤在本地启动。

## 功能概览

- 公开 GitHub Python 仓库校验与浅克隆。
- 任务卡、上下文包（文件/行号/调用关系/测试文件）、unified diff 预览。
- 只读审查模式：审查/分析类需求跳过补丁生成与容器验证，直接输出审查报告。
- Docker 容器内安装依赖并执行测试；测试阶段 `network=none`。
- 基线测试对比：只有补丁引入的新失败才判定为失败；环境基线失败会标记 `TODO:DEGRADED`。
- 验证失败回传 Coder 重试（1–3 轮），`PASS / FAIL / INFRA_ERROR` 三态结果。
- 语义审查报告（摘要 + 严重度/文件/行/建议）。
- 会话新建/切换/搜索/删除、草稿保存、停止任务、失败或停止后重跑。
- 工作台对话式交互：自然语言发起任务并自动路由（代码修改 / 只读审查）；对话气泡按时间顺序展示进度与结构化结果，支持多轮追问、任务状态标识与终止运行中任务，对话记录按会话持久化。
- SSE 实时阶段事件，支持断线按 `Last-Event-ID` 回放最近 200 条。
- 运行配置可在页面修改（仅当前进程生效），启动时做 Docker / DeepSeek 环境预检。

## 技术栈

- Python 3.12.13（uv 管理）
- FastAPI + Uvicorn（单进程、单 worker）
- Pydantic v2 + pydantic-settings
- DeepSeek OpenAI 兼容接口（`deepseek-flash`，默认关闭 thinking）
- Git CLI、Docker SDK for Python
- 原生 HTML / CSS / JavaScript（无构建链）

## 目录结构

```text
编码提效助手/
├── backend/
│   ├── app/
│   │   ├── api/          # HTTP / SSE 接口
│   │   ├── agents/       # Orchestrator / Context / Coder / Verifier / Reviewer
│   │   ├── core/         # 任务编排、事件、幂等、异常、日志
│   │   ├── services/     # Git、Docker、LLM、diff、检索、工作目录
│   │   ├── sessions/     # 内存会话与任务
│   │   ├── models/       # 请求/响应模型
│   │   ├── prompts/      # 提示词
│   │   └── main.py       # 应用入口
│   ├── tests/            # pytest
│   ├── pyproject.toml
│   └── uv.lock
├── frontend/             # 原生单页前端
├── docs/                 # PRD 与设计文档
├── prototype/            # 交互原型（仅参考）
├── .env.example
└── README.md
```

## 前置条件

1. **Python 3.12.13**：推荐由 uv 安装。
2. **uv**：用于依赖与虚拟环境管理。
3. **Docker Desktop**：`docker ps` 可用；验证阶段会构建任务依赖镜像并运行测试容器。
4. **DeepSeek API Key**：写入 `backend/.env`，不要提交到 Git。
5. **网络**：可访问 GitHub（克隆仓库）与 Docker Hub / PyPI（首次拉取镜像与安装依赖）。

> 本机当前已存在 `backend/.python`（Python 3.12.13，已被 `.gitignore` 忽略）和 `backend/.venv`。
> 换机部署时需要自行安装 Python 3.12.13，再执行 `uv sync`。

## 配置

```powershell
Copy-Item .env.example backend/.env
```

编辑 `backend/.env`，至少填写：

```dotenv
DEEPSEEK_API_KEY=你的_key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
APP_HOST=127.0.0.1
APP_PORT=8010
```

其余可选项见 `.env.example`。页面“运行配置”中修改的限额写入本地 SQLite，重启后保留；`.env` 只提供初始默认值。

## 启动

```powershell
cd backend
uv sync
uv run python -m app
```

启动成功输出示例：

```text
INFO:     Uvicorn running on http://127.0.0.1:8010
INFO:     Application startup complete.
```

浏览器打开 <http://127.0.0.1:8010>。

> 只允许监听回环地址；`APP_HOST` 为非回环地址时启动会失败。
> 如果端口被占用，修改 `APP_PORT` 后重启。

## 验证

```powershell
# 健康检查
curl.exe http://127.0.0.1:8010/api/v1/health

# 环境预检（Docker / DeepSeek）
curl.exe http://127.0.0.1:8010/api/v1/system/status

# 后端测试
cd backend
uv run pytest -q
```

测试覆盖 API、幂等、会话上限、diff 应用、验证基线/失败/INFRA_ERROR/静态降级等。

## 主链路说明

1. 输入公开仓库与需求，前端创建任务并订阅 SSE。
2. 后端克隆仓库，生成任务卡与上下文包。
3. 构建任务依赖镜像（允许联网安装依赖），在干净仓库上运行**基线测试**。
4. Coder 生成 unified diff，`git apply --recount` 校验并应用。
5. 在 `network=none` 容器中运行测试：
   - 新增失败 → `FAIL`，回传日志重试；
   - 仅基线已有失败 → `PASS` + `TODO:DEGRADED`；
   - Docker/依赖问题 → `INFRA_ERROR`，不自动重试。
6. Reviewer 输出审查报告，任务完成。

## 降级与限制

- 未探测到测试命令时降级为 `python -m compileall`，标记 `TODO:DEGRADED`。
- 关键词未命中且模型未选出文件时返回空上下文，标记 `TODO:DEGRADED`，不编造文件。
- 任务超时按“有效执行时长”计算，镜像构建耗时不计入；镜像构建本身有独立超时。
- 首版同一时间只执行一个任务；会话/任务/日志/事件存本地 SQLite，服务重启后恢复，重启时仍在运行的任务会被标记为失败。
- 支持公开的 Python、JavaScript/TypeScript、Go、Java 仓库；其他语言返回 `UNSUPPORTED_LANGUAGE`；不做私有仓库鉴权、不提交 PR、不写回远程仓库。
- 测试容器默认以 root 运行；后续可增加非 root 与更多隔离限制。
- Docker 不可用不影响只读审查任务；代码修改任务会在验证阶段失败。
- GitHub 直连不可用的网络环境需要自行配置可用代理或镜像，本项目未内置镜像重写。

## 安全约定

- `.env` 与 `backend/.env` 已加入 `.gitignore`，任何密钥不得提交。
- API 只监听 `127.0.0.1`，首版无账号体系与 RBAC。
- 错误响应不返回堆栈、绝对路径与密钥。
- 仓库代码与上下文视为不可信输入，提示词中明确限制提示注入。
