/* ============================================================
   mock.js — 原型单一数据源
   - 4 个演示场景：修 Bug（含重试）/ 补测试 / 静态降级 / 基础设施错误
   - 每个场景包含任务卡、上下文包、diff、验证结果、审查报告与流式事件脚本
   - 所有数据均为本地模拟，不调用真实模型或 Docker
   ============================================================ */

window.DB = (function () {
  /* ---------------- 场景 1：修 Bug（第 1 轮 FAIL → 第 2 轮 PASS） ---------------- */

  var bugfixDiffRound1 = [
    'diff --git a/src/click/utils.py b/src/click/utils.py',
    'index 3c1f9a2..8d4e1b7 100644',
    '--- a/src/click/utils.py',
    '+++ b/src/click/utils.py',
    '@@ -128,6 +128,10 @@ def make_default_short_help(help: str, max_length: int = 45) -> str:',
    '+    if help == "":',
    '+        return ""',
    '+',
    '     words = help.split()',
    '     total_length = 0',
    '     result: t.List[str] = []',
    'diff --git a/tests/test_utils.py b/tests/test_utils.py',
    'index 51a0c33..9f2e410 100644',
    '--- a/tests/test_utils.py',
    '+++ b/tests/test_utils.py',
    '@@ -58,6 +58,16 @@ def test_make_default_short_help_no_truncation():',
    '     assert make_default_short_help(text) == text',
    ' ',
    ' ',
    '+def test_empty_help_returns_empty_string():',
    '+    assert make_default_short_help("") == ""',
    '+',
    '+',
    '+def test_none_help_returns_empty_string():',
    '+    assert make_default_short_help(None) == ""',
    '+',
    '+',
    ' def test_make_default_short_help_truncation():'
  ].join('\n');

  var bugfixDiffRound2 = [
    'diff --git a/src/click/utils.py b/src/click/utils.py',
    'index 8d4e1b7..c72b0f4 100644',
    '--- a/src/click/utils.py',
    '+++ b/src/click/utils.py',
    '@@ -128,8 +128,8 @@ def make_default_short_help(help: str, max_length: int = 45) -> str:',
    '-    if help == "":',
    '-        return ""',
    '+    if not help:',
    '+        return ""',
    ' ',
    '     words = help.split()',
    '     total_length = 0',
    '     result: t.List[str] = []'
  ].join('\n');

  var testsDiff = [
    'diff --git a/tests/test_utils_links.py b/tests/test_utils_links.py',
    'new file mode 100644',
    'index 0000000..e69de29',
    '--- /dev/null',
    '+++ b/tests/test_utils_links.py',
    '@@ -0,0 +1,35 @@',
    '+import pytest',
    '+',
    '+from requests.utils import parse_header_links',
    '+',
    '+',
    '+def test_single_link():',
    '+    value = \'<https://api.example.com/users>; rel="next"\'',
    '+    assert parse_header_links(value) == [',
    '+        {"url": "https://api.example.com/users", "rel": "next"}',
    '+    ]',
    '+',
    '+',
    '+def test_multiple_links_with_params():',
    '+    value = (',
    '+        \'<https://api.example.com/users?page=2>; rel="next"; title="第二页",\'',
    '+        \' <https://api.example.com/users?page=9>; rel="last"\'',
    '+    )',
    '+    links = parse_header_links(value)',
    '+    assert len(links) == 2',
    '+    assert links[1]["rel"] == "last"',
    '+    assert links[0]["title"] == "第二页"',
    '+',
    '+',
    '+@pytest.mark.parametrize("value", ["", "<>", "not-a-link"])',
    '+def test_invalid_and_escaped_inputs(value):',
    '+    assert parse_header_links(value) == []'
  ].join('\n');

  var degradedDiff = [
    'diff --git a/peewee.py b/peewee.py',
    'index e01c8f2..77ab103 100644',
    '--- a/peewee.py',
    '+++ b/peewee.py',
    '@@ -3110,8 +3110,13 @@ class SqliteExtDatabase(SqliteDatabase):',
    '     def with_timeout(self, timeout: int) -> "SqliteExtDatabase":',
    '+        if not isinstance(timeout, int) or isinstance(timeout, bool):',
    '+            raise TypeError("timeout 必须是整数秒")',
    '+        if timeout < 0:',
    '+            raise ValueError("timeout 不能为负数")',
    '+',
    '         self._timeout = timeout',
    '         return self'
  ].join('\n');

  var infraDiff = [
    'diff --git a/typer/main.py b/typer/main.py',
    'index 71c0aa3..b2d9e10 100644',
    '--- a/typer/main.py',
    '+++ b/typer/main.py',
    '@@ -812,8 +812,10 @@ def _help_width() -> int:',
    '     """计算帮助文本可用宽度。"""',
    '-    return shutil.get_terminal_size().columns',
    '+    columns = shutil.get_terminal_size().columns',
    '+    width = max(columns, 40)',
    '+    return width - 4',
    ' ',
    ' ',
    ' def format_help_text(text: str) -> str:'
  ].join('\n');

  var scenarios = {
    bugfix: {
      key: 'bugfix',
      label: '修 Bug（含重试）',
      title: '修复 click 空输入缺陷',
      repo: 'https://github.com/pallets/click',
      requirement: '修复 click.utils.make_default_short_help 在 description 为 None 时抛出 AttributeError 的问题，并补充空串与 None 的回归测试。',
      mockDurationMs: 18400,
      taskCard: {
        goal: '修复 make_default_short_help 在 None 输入下抛 AttributeError 的缺陷，并补充空字符串 / None 的回归测试。',
        constraints: [
          '改动限定在 src/click/utils.py 与 tests/test_utils.py',
          '不改变现有帮助文本截断行为与返回值格式',
          '仅使用标准库，不新增第三方依赖'
        ],
        acceptance: [
          'make_default_short_help(None) 返回空字符串',
          'make_default_short_help("") 返回空字符串',
          '现有 pytest 用例全部通过'
        ]
      },
      context: {
        files: [
          { path: 'src/click/utils.py', ranges: 'L115-L172', role: '实现' },
          { path: 'tests/test_utils.py', ranges: 'L40-L78', role: '测试' },
          { path: 'src/click/core.py', ranges: 'L206-L238', role: '调用方' }
        ],
        callGraph: 'Command.get_help → make_default_short_help → 帮助文本截断',
        testFiles: ['tests/test_utils.py'],
        gitLog: ['a9f3c21 chore: bump version to 8.1.7', '4d0e8ba refactor: 统一 help 截断实现']
      },
      diffs: [
        { round: 1, raw: bugfixDiffRound1 },
        { round: 2, raw: bugfixDiffRound2 }
      ],
      verifies: [
        {
          round: 1,
          status: 'FAIL',
          exit_code: 1,
          cmd: 'python -m pytest -q',
          duration_ms: 2410,
          image: 'python:3.12-slim',
          network: '禁用',
          stdout: [
            '..........................F',
            '=================================== FAILURES ===================================',
            '_______________________ test_none_help_returns_empty_string ____________________',
            '',
            '    def test_none_help_returns_empty_string():',
            '>       assert make_default_short_help(None) == ""',
            'E       AttributeError: \'NoneType\' object has no attribute \'split\'',
            '',
            'tests/test_utils.py:66: AttributeError',
            '=========================== short test summary info ============================',
            'FAILED tests/test_utils.py::test_none_help_returns_empty_string - AttributeError',
            '1 failed, 24 passed in 2.41s'
          ].join('\n'),
          stderr: ''
        },
        {
          round: 2,
          status: 'PASS',
          exit_code: 0,
          cmd: 'python -m pytest -q',
          duration_ms: 1842,
          image: 'python:3.12-slim',
          network: '禁用',
          stdout: '........................ 24 passed in 1.38s',
          stderr: ''
        }
      ],
      review: {
        summary: '改动聚焦在单个工具函数，修复了 None 输入下的 AttributeError，并补充了对应回归测试。无阻断性问题，建议补齐类型注解与空白字符串用例。',
        issues: [
          {
            severity: 'medium',
            file: 'src/click/utils.py',
            line: 131,
            message: 'help 的类型注解仍为 str，但新逻辑已显式接受 None。',
            suggestion: '将签名改为 help: str | None，并在 docstring 中注明空值返回空字符串。'
          },
          {
            severity: 'low',
            file: 'tests/test_utils.py',
            line: 66,
            message: '尚未覆盖纯空白字符串（如 "   "）的分支。',
            suggestion: '补充 test_whitespace_help 用例，确认返回空字符串。'
          }
        ]
      },
      events: [
        { delay: 500, type: 'stage', stage: 'cloning', status: 'running', message: '校验仓库 URL 通过，开始浅克隆（depth=1）' },
        { delay: 1100, type: 'stage', stage: 'cloning', status: 'done', message: '克隆完成 · 默认分支 main · 1,284 个文件 / 16.2 MB' },
        { delay: 600, type: 'stage', stage: 'planning', status: 'running', message: 'Orchestrator 解析需求，生成任务卡' },
        { delay: 650, type: 'taskcard' },
        { delay: 300, type: 'stage', stage: 'planning', status: 'done', message: '任务卡已生成 · 目标 1 项 / 约束 3 项' },
        { delay: 500, type: 'stage', stage: 'context', status: 'running', message: '检索关键词 make_default_short_help、None、split' },
        { delay: 1100, type: 'context' },
        { delay: 300, type: 'stage', stage: 'context', status: 'done', message: '上下文包就绪 · 3 个文件 · 调用链 1 条' },
        { delay: 500, type: 'stage', stage: 'coding', status: 'running', round: 1, message: 'Coder 第 1 轮：基于上下文包生成 unified diff' },
        { delay: 1200, type: 'diff', round: 1 },
        { delay: 300, type: 'stage', stage: 'coding', status: 'done', round: 1, message: 'diff 自检通过：语法可解析、可应用' },
        { delay: 450, type: 'stage', stage: 'verifying', status: 'running', round: 1, message: 'Verifier 启动容器 python:3.12-slim，执行 pytest -q' },
        { delay: 1400, type: 'verify', round: 1 },
        { delay: 350, type: 'stage', stage: 'verifying', status: 'retry', round: 1, message: '第 1 轮 FAIL · 1 failed / 24 passed，错误日志回传 Coder' },
        { delay: 450, type: 'stage', stage: 'coding', status: 'running', round: 2, message: 'Coder 第 2 轮：依据 NoneType 报错修复守卫条件（1/3）' },
        { delay: 1200, type: 'diff', round: 2 },
        { delay: 300, type: 'stage', stage: 'coding', status: 'done', round: 2, message: '第 2 轮 diff 已应用 · 1 个文件 +2 -2' },
        { delay: 450, type: 'stage', stage: 'verifying', status: 'running', round: 2, message: '第 2 轮：重新执行 pytest -q' },
        { delay: 1500, type: 'verify', round: 2 },
        { delay: 250, type: 'stage', stage: 'verifying', status: 'done', round: 2, message: '第 2 轮验证 PASS · 24 passed' },
        { delay: 500, type: 'stage', stage: 'reviewing', status: 'running', message: 'Reviewer 基于 diff、上下文与验证结果做语义审查' },
        { delay: 1300, type: 'review' },
        { delay: 250, type: 'stage', stage: 'reviewing', status: 'done', message: '审查完成 · 2 项建议 / 0 项阻断' },
        { delay: 400, type: 'stage', stage: 'done', status: 'done', message: '任务完成，可查看 diff、验证结果与审查意见' }
      ]
    },

    /* ---------------- 场景 2：补测试（一次通过，审查未发现问题） ---------------- */

    tests: {
      key: 'tests',
      label: '补测试（一次通过）',
      title: '补测试 · parse_header_links',
      repo: 'https://github.com/psf/requests',
      requirement: '为 requests.utils.parse_header_links 补充单元测试，覆盖多链接、参数与非法输入场景。',
      mockDurationMs: 10200,
      taskCard: {
        goal: '为 parse_header_links 新增单元测试文件，覆盖单链接、多链接、URL 参数与非法输入。',
        constraints: [
          '只新增测试文件，不修改 requests/utils.py',
          '使用仓库既有的 pytest 风格与命名约定',
          '不引入新的测试依赖'
        ],
        acceptance: [
          '新增用例覆盖单链接 / 多链接 / 非法输入三类输入',
          'pytest 全量通过',
          '不改变生产代码与公共 API'
        ]
      },
      context: {
        files: [
          { path: 'src/requests/utils.py', ranges: 'L560-L598', role: '实现' },
          { path: 'tests/test_utils.py', ranges: 'L1-L60', role: '测试' }
        ],
        callGraph: 'Session.prepare_request → parse_header_links',
        testFiles: ['tests/test_utils.py'],
        gitLog: ['b1d8d0f docs: 更新兼容性说明', '5f2c7a1 feat: 支持 RFC 5988 链接解析']
      },
      diffs: [{ round: 1, raw: testsDiff }],
      verifies: [
        {
          round: 1,
          status: 'PASS',
          exit_code: 0,
          cmd: 'python -m pytest tests/test_utils_links.py -q',
          duration_ms: 1380,
          image: 'python:3.12-slim',
          network: '禁用',
          stdout: '............ 12 passed in 1.20s',
          stderr: ''
        }
      ],
      review: {
        summary: '未发现问题。本次改动仅新增测试文件，未触及生产代码，覆盖了单链接、多链接、URL 参数与非法输入。',
        issues: []
      },
      events: [
        { delay: 450, type: 'stage', stage: 'cloning', status: 'running', message: '校验仓库 URL 通过，开始浅克隆（depth=1）' },
        { delay: 1000, type: 'stage', stage: 'cloning', status: 'done', message: '克隆完成 · 默认分支 main · 3,412 个文件 / 41.8 MB' },
        { delay: 500, type: 'stage', stage: 'planning', status: 'running', message: 'Orchestrator 解析需求，生成任务卡' },
        { delay: 600, type: 'taskcard' },
        { delay: 250, type: 'stage', stage: 'planning', status: 'done', message: '任务卡已生成 · 目标 1 项 / 约束 3 项' },
        { delay: 450, type: 'stage', stage: 'context', status: 'running', message: '检索 parse_header_links 定义与既有测试风格' },
        { delay: 900, type: 'context' },
        { delay: 250, type: 'stage', stage: 'context', status: 'done', message: '上下文包就绪 · 2 个文件 · 测试风格样本 1 份' },
        { delay: 450, type: 'stage', stage: 'coding', status: 'running', round: 1, message: 'Coder 生成测试文件 tests/test_utils_links.py' },
        { delay: 1100, type: 'diff', round: 1 },
        { delay: 250, type: 'stage', stage: 'coding', status: 'done', round: 1, message: 'diff 自检通过：仅新增文件，不影响生产代码' },
        { delay: 400, type: 'stage', stage: 'verifying', status: 'running', round: 1, message: 'Verifier 在容器内执行新增测试文件' },
        { delay: 1200, type: 'verify', round: 1 },
        { delay: 250, type: 'stage', stage: 'verifying', status: 'done', round: 1, message: '验证 PASS · 12 passed / 0 failed' },
        { delay: 450, type: 'stage', stage: 'reviewing', status: 'running', message: 'Reviewer 审查测试质量与是否触碰生产代码' },
        { delay: 1100, type: 'review' },
        { delay: 250, type: 'stage', stage: 'reviewing', status: 'done', message: '审查完成 · 未发现问题' },
        { delay: 350, type: 'stage', stage: 'done', status: 'done', message: '任务完成，可查看 diff、验证结果与审查意见' }
      ]
    },

    /* ---------------- 场景 3：静态降级（无测试命令，TODO:DEGRADED） ---------------- */

    degraded: {
      key: 'degraded',
      label: '静态降级（无测试命令）',
      title: '静态降级 · with_timeout 校验',
      repo: 'https://github.com/coleifer/peewee',
      requirement: '为 SqliteExtDatabase.with_timeout 增加入参校验，仓库中没有现成的 pytest 配置。',
      mockDurationMs: 10100,
      taskCard: {
        goal: '为 with_timeout 增加类型与取值范围校验，在缺少测试框架时以静态检查兜底。',
        constraints: [
          '只修改 peewee.py 中的 with_timeout 方法',
          '保持链式调用返回值不变',
          '不引入新依赖'
        ],
        acceptance: [
          '非整数入参抛出 TypeError',
          '负数入参抛出 ValueError',
          '可编译 / 可静态检查通过'
        ]
      },
      context: {
        files: [
          { path: 'peewee.py', ranges: 'L3080-L3140', role: '实现' }
        ],
        callGraph: 'SqliteExtDatabase.with_timeout → _timeout 配置写入',
        testFiles: [],
        gitLog: ['e4a91d7 chore: 更新 docs 链接', '1c7f0a2 fix: 兼容 sqlite3 新版 API']
      },
      diffs: [{ round: 1, raw: degradedDiff }],
      verifies: [
        {
          round: 1,
          status: 'PASS',
          degraded: true,
          exit_code: 0,
          cmd: 'python -m compileall -q peewee.py',
          duration_ms: 2140,
          image: 'python:3.12-slim',
          network: '禁用',
          stdout: 'Listing \'peewee.py\'...\nCompiling \'peewee.py\'...\n静态检查通过：未发现语法错误。',
          stderr: '',
          note: 'TODO:DEGRADED: 未探测到 pytest / unittest 测试命令，已降级为 Python 语法编译检查。'
        }
      ],
      review: {
        summary: '改动为防御性参数校验，与仓库既有风格一致；但仓库缺少测试套件，验证覆盖有限，建议后续补充最小回归用例。',
        issues: [
          {
            severity: 'low',
            file: 'peewee.py',
            line: 3113,
            message: 'timeout 为 0 是否应视为合法值？当前仅拒绝负数。',
            suggestion: '在 docstring 中明确 0 表示“不限制超时”，避免调用方误解。'
          }
        ]
      },
      events: [
        { delay: 450, type: 'stage', stage: 'cloning', status: 'running', message: '校验仓库 URL 通过，开始浅克隆（depth=1）' },
        { delay: 1000, type: 'stage', stage: 'cloning', status: 'done', message: '克隆完成 · 默认分支 master · 214 个文件 / 6.4 MB' },
        { delay: 500, type: 'stage', stage: 'planning', status: 'running', message: 'Orchestrator 解析需求，生成任务卡' },
        { delay: 600, type: 'taskcard' },
        { delay: 250, type: 'stage', stage: 'planning', status: 'done', message: '任务卡已生成 · 目标 1 项 / 约束 3 项' },
        { delay: 450, type: 'stage', stage: 'context', status: 'running', message: '定位 SqliteExtDatabase.with_timeout 定义' },
        { delay: 900, type: 'context' },
        { delay: 250, type: 'stage', stage: 'context', status: 'done', message: '上下文包就绪 · 1 个文件 · 未发现测试目录' },
        { delay: 450, type: 'stage', stage: 'coding', status: 'running', round: 1, message: 'Coder 生成参数校验补丁' },
        { delay: 1100, type: 'diff', round: 1 },
        { delay: 250, type: 'stage', stage: 'coding', status: 'done', round: 1, message: 'diff 自检通过：改动限定在目标方法内' },
        { delay: 450, type: 'stage', stage: 'verifying', status: 'running', round: 1, message: '探测测试命令：pytest 与 unittest 均不可用，准备降级' },
        { delay: 1300, type: 'verify', round: 1 },
        { delay: 300, type: 'stage', stage: 'verifying', status: 'degraded', round: 1, message: '静态检查 PASS · 已标注 TODO:DEGRADED' },
        { delay: 500, type: 'stage', stage: 'reviewing', status: 'running', message: 'Reviewer 审查参数校验逻辑与边界条件' },
        { delay: 1100, type: 'review' },
        { delay: 250, type: 'stage', stage: 'reviewing', status: 'done', message: '审查完成 · 1 项建议 / 0 项阻断' },
        { delay: 350, type: 'stage', stage: 'done', status: 'done', message: '任务完成，注意验证结果已降级，覆盖有限' }
      ]
    },

    /* ---------------- 场景 4：基础设施错误（INFRA_ERROR，不误报为代码失败） ---------------- */

    infra: {
      key: 'infra',
      label: '基础设施错误',
      title: '依赖安装失败 · typer CLI',
      repo: 'https://github.com/tiangolo/typer',
      requirement: '升级依赖并修复 CLI 帮助输出在窄终端下的换行问题。',
      mockDurationMs: 15900,
      taskCard: {
        goal: '修复帮助输出在窄终端下的换行问题，同时兼容项目现有依赖版本。',
        constraints: [
          '保持 CLI 参数与输出格式不变',
          '不引入与现有版本冲突的依赖',
          '改动限定在 typer/main.py'
        ],
        acceptance: [
          '窄终端（40 列）下帮助文本不溢出',
          '现有测试全部通过',
          '依赖可正常安装'
        ]
      },
      context: {
        files: [
          { path: 'typer/main.py', ranges: 'L790-L840', role: '实现' },
          { path: 'requirements.txt', ranges: 'L1-L24', role: '依赖' }
        ],
        callGraph: 'Typer.__call__ → format_help_text → _help_width',
        testFiles: ['tests/test_help.py'],
        gitLog: ['9ab3c21 docs: 补充窄终端示例', '77de1f0 feat: 支持自定义帮助宽度']
      },
      diffs: [{ round: 1, raw: infraDiff }],
      verifies: [],
      review: null,
      failure: {
        stage: 'verifying',
        stageLabel: '容器化验证',
        reason: '依赖安装失败，判为 INFRA_ERROR（环境错误），不计入代码失败。',
        lastLog: [
          'Collecting pandas==2.3.9',
          '  Could not find a version that satisfies the requirement pandas==2.3.9',
          'ERROR: No matching distribution found for pandas==2.3.9',
          '',
          'exit code: 1',
          '建议：检查 requirements.txt 中的版本约束，或确认镜像内是否可访问依赖源。'
        ].join('\n')
      },
      events: [
        { delay: 450, type: 'stage', stage: 'cloning', status: 'running', message: '校验仓库 URL 通过，开始浅克隆（depth=1）' },
        { delay: 1000, type: 'stage', stage: 'cloning', status: 'done', message: '克隆完成 · 默认分支 master · 486 个文件 / 9.1 MB' },
        { delay: 500, type: 'stage', stage: 'planning', status: 'running', message: 'Orchestrator 解析需求，生成任务卡' },
        { delay: 600, type: 'taskcard' },
        { delay: 250, type: 'stage', stage: 'planning', status: 'done', message: '任务卡已生成 · 目标 1 项 / 约束 3 项' },
        { delay: 450, type: 'stage', stage: 'context', status: 'running', message: '定位帮助文本宽度计算与依赖声明' },
        { delay: 900, type: 'context' },
        { delay: 250, type: 'stage', stage: 'context', status: 'done', message: '上下文包就绪 · 2 个文件 · 依赖文件 1 份' },
        { delay: 450, type: 'stage', stage: 'coding', status: 'running', round: 1, message: 'Coder 生成宽度兜底补丁' },
        { delay: 1100, type: 'diff', round: 1 },
        { delay: 250, type: 'stage', stage: 'coding', status: 'done', round: 1, message: 'diff 自检通过：语法可解析、可应用' },
        { delay: 450, type: 'stage', stage: 'verifying', status: 'running', round: 1, message: 'Verifier 构建容器并安装 requirements.txt 依赖' },
        {
          delay: 1500,
          type: 'verify',
          round: 1,
          inline: {
            round: 1,
            status: 'INFRA_ERROR',
            exit_code: 1,
            cmd: 'pip install -r requirements.txt',
            duration_ms: 42100,
            image: 'python:3.12-slim',
            network: '禁用',
            stdout: '',
            stderr: [
              'Collecting pandas==2.3.9',
              '  Could not find a version that satisfies the requirement pandas==2.3.9',
              'ERROR: No matching distribution found for pandas==2.3.9'
            ].join('\n')
          }
        },
        { delay: 300, type: 'stage', stage: 'verifying', status: 'failed', round: 1, message: '环境错误：依赖安装失败（INFRA_ERROR）' },
        { delay: 400, type: 'fail' }
      ]
    }
  };

  /* ---------------- 示例卡片 / 场景选项 / 种子会话 ---------------- */

  var examples = [
    {
      scenario: 'bugfix',
      tag: '失败重试 ×2',
      title: '修 Bug · 空输入缺陷',
      repo: 'https://github.com/pallets/click',
      requirement: scenarios.bugfix.requirement
    },
    {
      scenario: 'tests',
      tag: '一次通过',
      title: '补测试 · 链接解析',
      repo: 'https://github.com/psf/requests',
      requirement: scenarios.tests.requirement
    },
    {
      scenario: 'degraded',
      tag: 'TODO:DEGRADED',
      title: '静态降级 · 无测试命令',
      repo: 'https://github.com/coleifer/peewee',
      requirement: scenarios.degraded.requirement
    }
  ];

  var scenarioOptions = [
    { key: 'auto', label: '自动匹配' },
    { key: 'bugfix', label: '修 Bug 重试' },
    { key: 'tests', label: '补测试' },
    { key: 'degraded', label: '静态降级' },
    { key: 'infra', label: '基础设施错误' }
  ];

  var seedDefs = [
    { id: 'seed-bugfix', scenario: 'bugfix', minutesAgo: 12 },
    { id: 'seed-tests', scenario: 'tests', minutesAgo: 38 },
    { id: 'seed-infra', scenario: 'infra', minutesAgo: 65 }
  ];

  var configDefaults = {
    maxRetry: 3,
    cloneTimeout: 120,
    containerTimeout: 300,
    maxContextFiles: 20,
    taskTimeout: 900
  };

  return {
    scenarios: scenarios,
    examples: examples,
    scenarioOptions: scenarioOptions,
    seedDefs: seedDefs,
    configDefaults: configDefaults
  };
})();
