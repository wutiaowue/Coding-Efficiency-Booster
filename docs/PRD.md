# 编码提效助手 — 产品需求文档（PRD）

## 1. 文档信息

| 项 | 内容 |
|---|---|
| 产品名称 | 编码提效助手 |
| 文档版本 | v1.3（多语言仓库支持） |
| 文档状态 | 待评审 |
| 编写日期 | 2026-12-03 |
| 关联文档 | `CLAUDE.md`（核心行为准则与开发流程） |

## 2. 产品概述

### 2.1 背景与问题

开发者在日常研发中，大量时间消耗在"读代码找位置、改代码、跑测试验证、自查有没有漏边界"这类重复劳动上。通用聊天式 AI 能写代码片段，但缺少"贴合真实仓库上下文 + 真实验证 + 可审计结果"的闭环，产出常不可直接使用。

### 2.2 产品定位

面向代码仓库的**软件研发提效助手**。用户提交一个 GitHub 仓库地址和一句自然语言需求，系统由五个智能体协作，完成"定位上下文 → 生成补丁 → 容器内验证 → 语义审查 → 展示 diff"的端到端闭环。首版支持 Python、JavaScript/TypeScript、Go、Java 四类公开仓库，语言能力通过统一的适配层接入。

### 2.3 目标用户

- 需要快速修小 bug、补测试、做小范围重构的开发者。
- 希望用 AI 完成"可验证的代码改动"，而不只是拿到一段无法运行的代码片段的工程师。

### 2.4 非目标（Out of Scope，首版明确不做）

- 私有仓库的鉴权访问（首版仅公开仓库）。
- 自动创建分支 / 提交 PR / 写回远程仓库（首版只展示 diff）。
- Python、JavaScript/TypeScript、Go、Java 之外的语言仓库（C/C++、Rust、PHP 等，后续按语言适配清单接入）。
- 单仓库内多语言混合工程（如前后端同仓、monorepo）：首版按单一主语言处理并在任务卡注明，不做多语言联合验证。
- GitHub Issue / PR 关联读取。
- 多用户账号体系、权限管理、服务化数据库（PostgreSQL 等）。
- 大型跨模块重构、架构级改动。

## 3. 用户与场景

### 3.1 用户画像

| 画像 | 特征 | 核心诉求 |
|---|---|---|
| 独立开发者 | 维护自己的开源/个人项目（Python / JavaScript / TypeScript / Go / Java） | 快速修 bug、补测试，改动可验证 |
| 团队开发者 | 接手他人仓库、需要读懂上下文 | 先定位再改，减少盲改 |
| 学习者 | 想通过真实仓库练习 | 看到"定位→改动→验证→审查"的完整过程 |

### 3.2 典型场景

1. **修 Bug**：给定仓库与"某函数在某些输入下返回 None"，定位并修复。
2. **补测试**：给定仓库与"给某模块补单元测试"，生成测试用例。
3. **小范围重构**：给定仓库与"把某段重复逻辑抽成函数"，完成局部重构。
4. **加小功能**：给定仓库与"给某工具函数增加参数校验"，完成小改动。

### 3.3 用户故事

- 作为开发者，我希望能直接贴一个仓库地址并描述问题，而不必手动找文件。
- 作为开发者，我希望看到 Agent 每一步在做什么，而不是等一个黑盒结果。
- 作为开发者，我希望改动经过真实测试验证，并看到 diff 与审查意见后再决定是否采用。

## 4. 端到端核心流程

### 4.1 主流程

```
用户输入：GitHub 仓库 URL + 自然语言需求
      ↓
[1] 仓库接入：校验 URL → 克隆到 workspaces/{task_id}/repo（超时保护）→ 识别主语言并选择对应验证镜像
      ↓
[2] Orchestrator：解析需求，生成任务卡（目标 / 约束 / 验收建议），分派
      ↓
[3] Context Builder：文件树 + 关键词检索 + 依赖/调用分析 → 带行号上下文包
      ↓
[4] Coder：基于上下文包生成 unified diff，自检后应用
      ↓
[5] Verifier：在 Docker 容器内跑测试/lint/类型检查 → 机器判定
      ↓  失败且未超轮次（≤3）→ 回传错误日志给 Coder，回到 [4]
      ↓  通过 或 达到重试上限
[6] Reviewer：基于 diff + 上下文 + 验证结果做语义审查
      ↓
[7] 汇总：页面流式展示过程 + diff 预览 + 验证结果 + 审查意见
```

### 4.2 阶段状态

`cloning → planning → context → coding → verifying → reviewing → done / failed`

每个阶段的状态、开始/结束时间、关键输出摘要需通过流式通道推送到前端。

### 4.3 异常出口原则

任一阶段失败都必须把失败原因原样返回给前端并记录日志；**禁止把失败包装成成功文案，禁止吞掉异常**（遵循 CLAUDE.md 第 4 条）。

## 5. 多智能体设计（五角色）

### 5.1 协作总览

```
        ┌─────────────────────────────────────────┐
        │            Orchestrator（唯一全局状态）    │
        └───┬──────────────┬──────────────┬────────┘
            │              │              │
    ┌───────▼──────┐ ┌─────▼──────┐ ┌────▼───────┐
    │Context Builder│ │   Coder    │ │  Verifier  │
    └───────┬──────┘ └─────┬──────┘ └────┬───────┘
            │              │              │
            └──────────────┴──────────────┘
                           │
                    ┌──────▼──────┐
                    │  Reviewer   │
                    └─────────────┘
```

### 5.2 Orchestrator（编排器）

| 项 | 说明 |
|---|---|
| 职责 | 任务拆解、分派、汇总 diff、控制重试轮次；唯一持有全局任务状态 |
| 输入 | 仓库信息与主语言、用户自然语言需求、各 Agent 返回结果 |
| 输出 | 任务卡（目标/约束/验收建议）、阶段事件流、最终结果汇总 |
| 关键规则 | 重试上限默认 3 轮；任何阶段失败立即记录并决定重试或终止 |
| 失败处理 | 超限终止时输出失败阶段、最后一轮日志、失败原因 |

### 5.3 Context Builder（上下文构建器）

| 项 | 说明 |
|---|---|
| 职责 | 从仓库定位相关文件与调用链、读取 git 历史，产出带行号的上下文包 |
| 方法 | 文件树 + grep 关键词 + 依赖/调用关系 + LLM 选择文件（**首版不引入向量库**）；测试文件与依赖清单的识别按语言适配（见 8.1） |
| 输出 | 上下文包：文件路径、行号范围、代码片段、调用关系、相关测试文件 |
| 约束 | 文件数 ≤ `MAX_CONTEXT_FILES`（默认 20），总字符不超过模型上下文预算 |
| 失败处理 | 定位不到时返回空上下文包并明确说明，不编造文件 |

### 5.4 Coder（编码器）

| 项 | 说明 |
|---|---|
| 职责 | 基于上下文包生成补丁，并在提交前自检 |
| 输出 | 标准 unified diff，可应用到 `workspaces/{task_id}/repo` 的副本 |
| 自检 | 语法可解析、diff 可应用、改动范围与上下文文件一致 |
| 约束 | 单次改动默认限制在上下文包涉及文件内；超出需在结果中显式说明 |
| 失败处理 | diff 不可应用时重试一次；仍失败则报错并回传原始输出 |

### 5.5 Verifier（验证器）

| 项 | 说明 |
|---|---|
| 职责 | 在 Docker 容器内跑编译/单测/lint/类型检查，返回机器判定 |
| 环境 | 按仓库主语言选择官方镜像（Python `python:3.12-slim`、JS/TS `node:20-slim`、Go `golang:1.22`、Java `maven:3.9-eclipse-temurin-17`）；依赖安装命令与测试入口见 8.1 |
| 命令探测 | 每语言维护候选命令列表并按顺序探测（如 Python `pytest -q` → `python -m unittest`；JS `npm test` → `npx vitest run` → `npx jest`；Go `go test ./...`；Java `mvn -B test` → `gradle test`）；全部不可用时降级静态检查并标注 `TODO:DEGRADED` |
| 不支持语言 | 克隆完成后识别；未命中支持语言的构建文件时，任务在克隆阶段以 `UNSUPPORTED_LANGUAGE` 终止，不进入容器、不静默降级 |
| 输出 | `exit_code`、stdout/stderr 摘要、PASS/FAIL、耗时 |
| 约束 | 单轮执行超时 `CONTAINER_TIMEOUT_SEC`（默认 300s）；CPU/内存限额可配；测试阶段禁用网络 |
| 失败处理 | 环境错误与测试失败需区分：环境错误判为 `INFRA_ERROR`，不误报为代码失败 |

### 5.6 Reviewer（审查器）

| 项 | 说明 |
|---|---|
| 职责 | LLM 语义审查，弥补机器验证覆盖不到的语义问题 |
| 审查维度 | 逻辑漏洞、边界条件、安全隐患、是否符合仓库既有风格 |
| 输出 | 结构化审查报告：摘要 + 问题列表（严重度/文件/行/说明/建议） |
| 约束 | 只基于提供的 diff、上下文、验证结果审查，不臆测未提供的代码 |

### 5.7 协作契约（概念结构）

各 Agent 间以结构化对象传递，至少包含：

```
TaskCard      { task_id, repo_url, requirement, goal, constraints, acceptance_hint }
ContextPack   { files: [{path, ranges, snippet, role}], call_graph, test_files, git_log }
PatchResult   { diff, changed_files, self_check: {syntax_ok, applies_ok}, notes }
VerifyResult  { status: PASS|FAIL|INFRA_ERROR, exit_code, stdout_tail, stderr_tail, cmd, duration_ms }
ReviewReport  { summary, issues: [{severity, file, line, message, suggestion}] }
StageEvent    { task_id, stage, status, message, ts }
```

具体字段类型在项目设计阶段细化。

## 6. 功能需求（FR）与优先级

| 编号 | 功能 | 优先级 | 验收标准（可验证） |
|---|---|---|---|
| FR-1 | 仓库接入与克隆 | P0 | 输入合法公开仓库 URL，能克隆到 `workspaces/{task_id}/repo` 并返回仓库名/默认分支/主语言；非法 URL 明确报错；不支持的语言返回 `UNSUPPORTED_LANGUAGE`；克隆超时（默认 120s）有明确提示 |
| FR-2 | 任务输入与解析 | P0 | 输入自然语言需求（非空，≤2000 字）后，Orchestrator 产出含目标/约束/验收建议的任务卡，并在约束中注明仓库主语言 |
| FR-3 | 上下文构建 | P0 | 对演示仓库能定位到目标文件与相关测试文件；上下文包每条含文件路径与行号；文件数不超过配置上限；语言差异只影响文件识别规则，不改变上下文包结构 |
| FR-4 | 补丁生成与 diff 预览 | P0 | 生成可应用的 unified diff；页面正确展示文件级增删行；不可应用时明确报错而非静默；多语言仓库沿用同一 diff 协议与展示 |
| FR-5 | 容器化验证 | P0 | 测试通过样例返回 PASS；故意失败样例返回 FAIL 并回传错误日志；容器/环境错误返回 INFRA_ERROR；四类语言各自至少一个公开仓库样例可完成验证 |
| FR-6 | 审查报告 | P0 | 输出含摘要与问题列表（严重度/文件/行/建议）；无问题时明确输出"未发现问题" |
| FR-7 | 多轮对话与流式过程展示 | P0 | 页面按阶段实时推送进度（克隆/定位/生成/验证/审查/完成）；可在同一会话连续发起第二个任务并保留历史 |
| FR-8 | 重试与失败降级 | P0 | 验证失败触发 Coder 重试，最多 3 轮且每轮结果可查；超限终止并输出失败原因；测试命令探测失败时降级静态检查并标注 `TODO:DEGRADED` |
| FR-9 | 会话管理 | P0 | 支持新建/切换/搜索/删除会话，会话间数据隔离；会话与草稿写入本地 SQLite，页面刷新可重新拉取，服务重启后仍保留 |
| FR-10 | 多语言仓库支持 | P0 | 支持 Python、JavaScript/TypeScript、Go、Java 公开仓库；按 8.1 矩阵选择镜像与测试命令；四类语言各用至少一个公开仓库验证「解析定位准确、diff 可应用、容器验证可判定」；新增语言只需实现适配接口，不改动编排、SSE、diff 与审查链路 |

### 6.1 后续版本（非首版）

- P1：私有仓库 token 鉴权。
- P1：自动提 PR。
- P1：C/C++、Rust、PHP 等更多语言（按 8.1 适配接口接入）。
- P2：GitHub Issue 关联与账号体系（多语言方案不改变任务卡、事件与审查结构，接入时无需重构语言适配层）。

## 7. 非功能需求（NFR）

| 类别 | 要求 |
|---|---|
| 安全 | 代码执行仅发生在 Docker 容器内；仓库只读克隆；测试容器默认禁网；API Key 仅存后端 `.env`，绝不下发前端、不写入日志、不进提交 |
| 性能 | 首版单任务；并发任务 ≤2（可配）作为后续能力；克隆超时 120s；单轮容器执行 300s；单任务总超时 900s |
| 可靠性 | 所有异常向上传播并以明确错误返回；不吞异常、不伪造成功；每轮验证结果留痕 |
| 可用性 | 过程进度流式可见；失败时展示失败阶段与原因 |
| 可维护性 | 五 Agent 边界清晰、可单测；模型/超时/限额均走配置项，不硬编码；语言差异收敛在适配层，新增语言不改编排与接口 |

## 8. 关键技术前提与约束

1. **大模型**：DeepSeek，OpenAI 兼容接口。`base_url` 与具体模型名以官方文档为准，**编码前必须核实**（遵循 CLAUDE.md 第 2 条），核实前不写死。
2. **Python 运行时**：使用 uv 提供的 `CPython 3.12.13`，避免 3.14 缺少预编译依赖的问题。
3. **Docker**：依赖 Docker Desktop，执行前需确认 `docker ps` 可用；不可用时明确报错并给出启动指引。
4. **仓库语言**：首版支持 Python、JavaScript/TypeScript、Go、Java 四类公开仓库；依赖清单、测试入口与镜像通过统一的语言适配层识别，详见 8.1。
5. **前端**：单页静态 HTML + 原生 JS，不引入构建链；流式方案首版用 SSE。
6. **存储**：会话、任务、日志、事件与运行限额写入本地 SQLite（默认 `backend/data/app.db`）；页面刷新可重新拉取，服务重启后恢复，重启时仍处于运行中的任务标记为失败。

### 8.1 语言支持矩阵与能力边界

| 语言 | 识别依据 | 依赖安装 | 默认测试命令（按序探测） | 验证镜像 | 首版状态 |
|---|---|---|---|---|---|
| Python | `pyproject.toml` / `requirements.txt` / `setup.py` | 有 `requirements.txt` 时 `pip install -r`，否则 `pip install -e .` | `pytest -q` → `python -m unittest discover` → `compileall`（降级） | `python:3.12-slim` | 支持 |
| JavaScript / TypeScript | `package.json` | 有锁文件时 `npm ci`，否则 `npm install` | `npm test` → `npx vitest run` → `npx jest` | `node:20-slim` | 支持 |
| Go | `go.mod` | `go mod download` | `go test ./...` | `golang:1.22` | 支持 |
| Java | `pom.xml` / `build.gradle(.kts)` | 由 Maven / Gradle 按构建文件解析 | `mvn -B test` → `gradle test` | `maven:3.9-eclipse-temurin-17` | 支持 |

能力边界：

- **主语言判定**：同一仓库存在多个构建文件时，按 `pom.xml` → `build.gradle` → `package.json` → `go.mod` → `pyproject.toml` → `requirements.txt` 的顺序取主语言，并在任务卡约束中注明判定依据。
- **适配层职责**：只负责语言标识、依赖安装命令、测试命令候选、验证镜像与失败日志解析；克隆、任务卡、SSE 事件、diff 应用与展示、语义审查、SQLite 持久化均与语言无关。
- **扩展方式**：新增语言 = 新增一个适配实现 + 一条镜像映射 + 一组样例仓库测试，不改动编排与接口契约。
- **不支持语言**：克隆完成后立即识别；未命中上述构建文件时，任务在克隆阶段终止并返回 `UNSUPPORTED_LANGUAGE`，不进入编排、容器与审查。
- **混合工程**：单仓库多语言（前后端同仓、monorepo）按主语言处理并标注，不做多语言联合验证。
- **与后续能力的关系**：仍只展示 diff，不创建分支 / 不提 PR / 不写回远程；Issue/PR 读取与账号体系仍为后续版本，多语言不改变数据结构，接入时无需重构适配层。

## 9. 配置与环境变量

### 9.1 `.env` 键清单（示例，实际值由用户提供）

| 键 | 说明 | 是否敏感 |
|---|---|---|
| `DEEPSEEK_API_KEY` | DeepSeek API Key | 是（仅后端读取） |
| `DEEPSEEK_BASE_URL` | DeepSeek 兼容接口地址（待官方核实） | 否 |
| `DEEPSEEK_MODEL` | 模型名（待官方核实） | 否 |
| `APP_HOST` / `APP_PORT` | 服务监听地址/端口，默认 `127.0.0.1:8010` | 否 |
| `MAX_RETRY_ROUNDS` | 最大重试轮次，默认 3 | 否 |
| `CLONE_TIMEOUT_SEC` | 克隆超时，默认 120 | 否 |
| `CONTAINER_TIMEOUT_SEC` | 单轮容器执行超时，默认 300 | 否 |
| `TASK_TIMEOUT_SEC` | 单任务总超时，默认 900 | 否 |
| `MAX_CONTEXT_FILES` | 上下文文件数上限，默认 20 | 否 |
| `WORKSPACE_ROOT` | 任务工作目录根，默认 `./workspaces` | 否 |
| `DB_PATH` | SQLite 数据库文件，默认 `./data/app.db` | 否 |
| `CONTAINER_CPU_LIMIT` / `CONTAINER_MEM_LIMIT` | 容器资源限额 | 否 |

### 9.2 约定

- 提交 `.env.example`（仅键名与占位值），`.env` 加入忽略规则。
- 启动时若缺少 `DEEPSEEK_API_KEY`，服务应给出明确错误，不得以空 Key 继续运行。

### 9.3 建议目录结构（项目设计阶段细化）

```
编码提效助手/
├── CLAUDE.md
├── docs/PRD.md
├── prototype/
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py
│   │   ├── agents/          # orchestrator / context_builder / coder / verifier / reviewer
│   │   ├── services/        # repo / docker / llm / session
│   │   └── models/          # 协作契约数据结构
│   └── workspaces/
├── frontend/index.html
├── .env.example
└── README.md
```

## 10. 验收标准与最小主链路

### 10.1 前置条件

```
1. 已启动 Docker Desktop，且 docker ps 可正常返回
2. backend/.env 已配置 DEEPSEEK_API_KEY
3. 已为每种支持语言准备一个公开的小型仓库作为演示样本（Python / JavaScript-TypeScript / Go / Java）
```

### 10.2 启动（命令在编码阶段按实际实现落定）

```
cd backend
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8010
```

### 10.3 端到端验证

```
浏览器打开 http://127.0.0.1:8010
→ 输入演示仓库 URL + "修复某函数在空输入下返回 None 的缺陷"
→ 页面依次流式显示：克隆中 → 定位文件 → 生成补丁 → 容器执行 pytest → 审查中 → 完成
→ 预期结果：
   - 展示 unified diff（含文件路径与增删行）
   - 验证结果 PASS（或 FAIL 且附错误日志）
   - 审查报告含摘要与问题列表
```

### 10.4 判定

- 上述链路能稳定跑通一次，即视为 MVP 主链路达成。
- 任何一步失败都必须能看到明确的失败阶段与原因。

## 11. 风险与降级清单

| 风险 | 触发条件 | 处理策略 |
|---|---|---|
| Docker 不可用 | 守护进程未启动 | 启动前置检查；给出明确提示；不伪造验证结果 |
| 测试命令探测失败 | 仓库无 pytest/unittest 配置 | 降级为静态检查（语法/lint），就地标注 `TODO:DEGRADED: 未探测到测试命令` |
| 依赖安装失败 | 仓库依赖无法在容器内安装 | 返回 INFRA_ERROR 并附安装日志，不判为代码失败 |
| 克隆失败/超时 | 网络问题、仓库不存在 | 明确报错并终止，不放行后续阶段 |
| 模型输出非标准 diff | LLM 格式偏差 | 应用前校验；失败重试一次；仍失败则报错并回传原文 |
| 上下文定位偏差 | 关键词无法命中 | 返回空上下文并说明；不编造文件 |
| 根目录重命名失败 | IDE 占用目录 | 已确认由用户手动重命名；不复制绕过 |

> 所有降级点必须在代码中就地标注 `// TODO:DEGRADED: 原因`，并在交付时集中列出。

## 12. 里程碑（映射 CLAUDE.md 六阶段）

| 阶段 | 产出 |
|---|---|
| 1. 需求梳理 | 本 PRD |
| 2. 原型设计 | `prototype/` 下五智能体流水线可视化原型 |
| 3. 项目设计 | 架构图、模块划分、接口契约、目录结构 |
| 4. 编码实现 | FastAPI 后端 + 五 Agent + Docker 执行器 + 单页前端，先跑通最小主链路 |
| 5. Review 评审 | 代码审查 + 安全审查 |
| 6. 项目部署 | 启动说明（本地/容器化） |

## 13. 假设与待确认清单

### 13.1 已确认结论

- 定位：编码提效助手（面向代码仓库的研发提效）。
- 架构：五角色照搬（Orchestrator / Context Builder / Coder / Verifier / Reviewer）。
- 入口：网页对话应用；多轮连续对话 + 流式展示。
- 输入：GitHub 公开仓库 URL + 自然语言需求。
- 验证：Docker 容器隔离执行；按语言选择官方镜像（Python / JS-TS / Go / Java）。
- 输出：网页 diff 预览，不写回仓库。
- 模型：DeepSeek；后端：Python + FastAPI（uv / CPython 3.12.13）；前端：单页静态 HTML。

### 13.2 已代拍板的设计决策（评审可改）

1. 上下文定位不做向量库，用文件树 + grep + 依赖分析 + LLM 选文件。
2. 重试上限默认 3 轮。
3. 任务状态写入本地 SQLite，服务重启后恢复。
4. 每任务克隆到 `workspaces/{task_id}/repo`，结束按策略清理。
5. 演示仓库由我方为每种支持语言各选一个公开小型仓库。
6. 流式方案首版用 SSE。
7. 多语言采用「统一适配层 + 每语言独立官方镜像」，首版覆盖 Python、JavaScript/TypeScript、Go、Java。
8. 多语言不改变任务卡、事件、diff 与审查的数据结构，因此与后续 Issue 读取、账号体系兼容；首版仍只展示 diff，不提 PR、不写回远程。

### 13.3 编码前必须核实的事项

1. DeepSeek 的 `base_url` 与模型名（官方文档为准）。
2. Docker 镜像内 Python 版本与依赖安装方式的兼容性。
3. 演示仓库的测试命令与依赖声明形式（`requirements.txt` / `pyproject.toml`）。
