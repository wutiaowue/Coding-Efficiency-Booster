/* ============================================================
   app.js — 单页应用状态、渲染与交互
   数据源：mock.js（DB）  服务桩：api.js（Api）
   ============================================================ */

(function () {
  'use strict';

  /* ------------------------------------------------------------------
     Icons（Lucide，内联 SVG，零外部依赖）
     ------------------------------------------------------------------ */

  var ICONS = {
    github:
      '<path d="M15 22v-4a4.8 4.8 0 0 0-1-3.5c3 0 6-2 6-5.5.08-1.25-.27-2.48-1-3.5.28-1.15.28-2.35 0-3.5 0 0-1 0-3 1.5-2.64-.5-5.36-.5-8 0C6 2 5 2 5 2c-.3 1.15-.3 2.35 0 3.5A5.403 5.403 0 0 0 4 9c0 3.5 3 5.5 6 5.5-.39.49-.68 1.05-.85 1.65-.17.6-.22 1.23-.15 1.85v4"/><path d="M9 18c-4.51 2-5-2-7-2"/>',
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    menu: '<line x1="4" x2="20" y1="6" y2="6"/><line x1="4" x2="20" y1="12" y2="12"/><line x1="4" x2="20" y1="18" y2="18"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    'chevron-right': '<path d="m9 18 6-6-6-6"/>',
    'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    'check-circle': '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    'alert-triangle': '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    'alert-circle': '<circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    terminal: '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
    'git-branch': '<line x1="6" x2="6" y1="3" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
    route: '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/><circle cx="18" cy="5" r="3"/>',
    code: '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
    flask: '<path d="M10 2v7.31"/><path d="M14 9.3V1.99"/><path d="M8.5 2h7"/><path d="M14 9.3a6.5 6.5 0 1 1-4 0"/><path d="M5.52 16h12.96"/>',
    shield: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    copy: '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    square: '<rect width="18" height="18" x="3" y="3" rx="2"/>',
    refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
    trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
    'file-code': '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><polyline points="10 13 8 15 10 17"/><polyline points="14 13 16 15 14 17"/>',
    'arrow-up-right': '<path d="M7 17 17 7"/><path d="M7 7h10v10"/>'
  };

  function icon(name, size, cls) {
    var body = ICONS[name] || ICONS.info;
    return (
      '<svg class="' + (cls || '') + '" style="width:' + (size || 16) + 'px;height:' + (size || 16) + 'px" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      body +
      '</svg>'
    );
  }

  /* ------------------------------------------------------------------
     Constants
     ------------------------------------------------------------------ */

  var STAGES = [
    { key: 'cloning', label: '克隆', sub: 'INGEST', icon: 'git-branch', agent: 'Orchestrator' },
    { key: 'planning', label: '解析', sub: 'ORCH', icon: 'route', agent: 'Orchestrator' },
    { key: 'context', label: '定位', sub: 'CTX', icon: 'search', agent: 'Context Builder' },
    { key: 'coding', label: '编码', sub: 'CODER', icon: 'code', agent: 'Coder' },
    { key: 'verifying', label: '验证', sub: 'VERIFY', icon: 'flask', agent: 'Verifier' },
    { key: 'reviewing', label: '审查', sub: 'REVIEW', icon: 'shield', agent: 'Reviewer' },
    { key: 'done', label: '完成', sub: 'ORCH', icon: 'check', agent: 'Orchestrator' }
  ];

  var AGENTS = [
    { cn: '编排器', en: 'Orchestrator', icon: 'route', desc: '拆解 · 分派 · 重试' },
    { cn: '上下文构建', en: 'Context Builder', icon: 'search', desc: '文件树 · grep · 调用链' },
    { cn: '编码器', en: 'Coder', icon: 'code', desc: '生成 unified diff' },
    { cn: '验证器', en: 'Verifier', icon: 'flask', desc: '容器内跑 pytest' },
    { cn: '审查器', en: 'Reviewer', icon: 'shield', desc: '语义 · 边界 · 风险' }
  ];

  var STATUS_TEXT = { running: '运行中', done: '已完成', failed: '失败', stopped: '已停止' };
  var SEV_LABEL = { high: '高', medium: '中', low: '低' };
  var THEME_KEY = 'coding-assistant-theme';
  var THEME_OPTIONS = ['light', 'dark', 'system'];

  /* ------------------------------------------------------------------
     State
     ------------------------------------------------------------------ */

  var state = {
    sessions: [],
    activeSessionId: null,
    config: {},
    theme: { preference: 'system', resolved: 'dark' },
    draft: { repo: '', requirement: '', scenario: 'auto' },
    runningTaskId: null,
    runToken: null,
    autoFollow: false,
    scrollTargetTaskId: null,
    ui: {
      sessionQuery: '',
      settingsOpen: false,
      confirmDeleteId: null,
      logsOpen: {},
      closedFiles: {},
      diffRound: {},
      verifyRound: {},
      animatedTasks: {}
    }
  };

  var els = {};

  /* ------------------------------------------------------------------
     Utilities
     ------------------------------------------------------------------ */

  function $(id) {
    return document.getElementById(id);
  }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function pad(n) {
    return String(n).length < 2 ? '0' + n : String(n);
  }

  function uid(prefix) {
    return (prefix || 'id') + '-' + Math.random().toString(36).slice(2, 8);
  }

  function fmtTime(ts) {
    var d = new Date(ts);
    return pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function fmtClock(ts) {
    var d = new Date(ts);
    return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
  }

  function fmtDur(ms) {
    if (ms == null || isNaN(ms)) return '—';
    var total = Math.max(0, ms);
    var sec = total / 1000;
    if (sec < 60) return sec.toFixed(1) + 's';
    var m = Math.floor(sec / 60);
    var s = Math.round(sec % 60);
    return m + 'm ' + pad(s) + 's';
  }

  /* ------------------------------------------------------------------
     Theme (Light / Dark / System)
     ------------------------------------------------------------------ */

  function systemTheme() {
    if (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) return 'light';
    return 'dark';
  }

  function resolveTheme(preference) {
    if (preference === 'light' || preference === 'dark') return preference;
    return systemTheme();
  }

  function syncThemeSwitch() {
    if (!els.themeSwitch) return;
    var options = els.themeSwitch.querySelectorAll('[data-theme-set]');
    for (var i = 0; i < options.length; i += 1) {
      var active = options[i].getAttribute('data-theme-set') === state.theme.preference;
      options[i].classList.toggle('active', active);
      options[i].setAttribute('aria-pressed', active ? 'true' : 'false');
    }
  }

  function applyTheme(preference, persist) {
    var next = THEME_OPTIONS.indexOf(preference) === -1 ? 'system' : preference;
    state.theme.preference = next;
    state.theme.resolved = resolveTheme(next);
    document.documentElement.setAttribute('data-theme', state.theme.resolved);
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch (err) {
        /* 本地存储不可用时仅当前会话生效，不阻塞交互 */
      }
    }
    syncThemeSwitch();
  }

  function initTheme() {
    var saved = 'system';
    try {
      var stored = localStorage.getItem(THEME_KEY);
      if (THEME_OPTIONS.indexOf(stored) !== -1) saved = stored;
    } catch (err) {
      saved = 'system';
    }
    applyTheme(saved, false);

    if (!window.matchMedia) return;
    var mq = window.matchMedia('(prefers-color-scheme: light)');
    var onChange = function () {
      if (state.theme.preference === 'system') applyTheme('system', false);
    };
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange);
  }

  function activeSession() {
    for (var i = 0; i < state.sessions.length; i += 1) {
      if (state.sessions[i].id === state.activeSessionId) return state.sessions[i];
    }
    return null;
  }

  function findTask(taskId) {
    for (var i = 0; i < state.sessions.length; i += 1) {
      var tasks = state.sessions[i].tasks;
      for (var j = 0; j < tasks.length; j += 1) {
        if (tasks[j].id === taskId) return tasks[j];
      }
    }
    return null;
  }

  function findSessionOfTask(taskId) {
    for (var i = 0; i < state.sessions.length; i += 1) {
      var tasks = state.sessions[i].tasks;
      for (var j = 0; j < tasks.length; j += 1) {
        if (tasks[j].id === taskId) return state.sessions[i];
      }
    }
    return null;
  }

  /* ------------------------------------------------------------------
     Task lifecycle
     ------------------------------------------------------------------ */

  function createTask(scenario, repo, requirement) {
    return {
      id: uid('task'),
      scenarioKey: scenario.key,
      repo: repo,
      requirement: requirement,
      status: 'running',
      stageStates: {},
      currentStage: 'cloning',
      startedAt: Date.now(),
      endedAt: null,
      taskCard: null,
      context: null,
      diffs: [],
      verifies: [],
      review: null,
      failure: null,
      logs: [],
      enter: true,
      seeded: false,
      configSnapshot: Object.assign({}, state.config)
    };
  }

  function addLog(task, stage, level, message) {
    task.logs.push({ ts: fmtClock(Date.now()), stage: stage, level: level, message: message });
    if (task.logs.length > 80) task.logs.shift();
  }

  function levelFor(status) {
    if (status === 'failed' || status === 'stopped') return 'err';
    if (status === 'done' || status === 'degraded') return 'ok';
    return 'info';
  }

  function finishTask(task) {
    if (state.runningTaskId === task.id) {
      state.runningTaskId = null;
      state.runToken = null;
    }
  }

  function applyEvent(task, ev, scenario) {
    if (!task) return;

    switch (ev.type) {
      case 'stage': {
        var st = { status: ev.status, message: ev.message, ts: Date.now() };
        if (ev.round) st.round = ev.round;
        task.stageStates[ev.stage] = st;
        task.currentStage = ev.stage;
        addLog(task, ev.stage, levelFor(ev.status), ev.message);
        if (ev.stage === 'done' && ev.status === 'done') {
          task.status = 'done';
          task.endedAt = Date.now();
          finishTask(task);
        }
        break;
      }
      case 'taskcard': {
        task.taskCard = scenario.taskCard;
        addLog(task, 'planning', 'ok', '任务卡已生成 · 目标 / 约束 / 验收建议');
        break;
      }
      case 'context': {
        task.context = scenario.context;
        addLog(task, 'context', 'ok', '上下文包已组装 · ' + (scenario.context.files || []).length + ' 个文件');
        break;
      }
      case 'diff': {
        var diff = null;
        for (var d = 0; d < scenario.diffs.length; d += 1) {
          if (scenario.diffs[d].round === ev.round) diff = scenario.diffs[d];
        }
        if (diff) task.diffs.push({ round: diff.round, raw: diff.raw });
        addLog(task, 'coding', 'ok', '第 ' + ev.round + ' 轮补丁已生成并应用');
        break;
      }
      case 'verify': {
        var verify = null;
        if (ev.inline) {
          verify = ev.inline;
        } else {
          for (var v = 0; v < (scenario.verifies || []).length; v += 1) {
            if (scenario.verifies[v].round === ev.round) verify = scenario.verifies[v];
          }
        }
        if (verify) {
          task.verifies = task.verifies.filter(function (x) {
            return x.round !== verify.round;
          });
          task.verifies.push(verify);
          task.verifies.sort(function (a, b) {
            return a.round - b.round;
          });
          addLog(
            task,
            'verifying',
            verify.status === 'PASS' ? 'ok' : verify.status === 'FAIL' ? 'err' : 'err',
            '第 ' + verify.round + ' 轮验证 ' + verify.status + (verify.degraded ? '（已降级）' : '') + ' · exit ' + verify.exit_code
          );
        }
        break;
      }
      case 'review': {
        task.review = scenario.review;
        var issueCount = (scenario.review && scenario.review.issues) ? scenario.review.issues.length : 0;
        addLog(task, 'reviewing', 'ok', issueCount ? '审查完成 · ' + issueCount + ' 项建议' : '审查完成 · 未发现问题');
        break;
      }
      case 'fail': {
        task.failure = ev.data || scenario.failure;
        task.status = 'failed';
        task.endedAt = Date.now();
        if (task.failure && task.failure.stage) {
          task.stageStates[task.failure.stage] = Object.assign({}, task.stageStates[task.failure.stage] || {}, {
            status: 'failed',
            message: task.failure.reason
          });
          task.currentStage = task.failure.stage;
        }
        addLog(task, task.failure ? task.failure.stage : 'done', 'err', task.failure ? task.failure.reason : '任务失败');
        finishTask(task);
        break;
      }
      default:
        break;
    }
  }

  function buildSeedSession(def) {
    var sc = DB.scenarios[def.scenario];
    var task = createTask(sc, sc.repo, sc.requirement);
    task.seeded = true;
    task.startedAt = Date.now() - def.minutesAgo * 60000;

    sc.events.forEach(function (ev) {
      applyEvent(task, ev, sc);
    });

    if (task.status === 'running') {
      task.status = 'done';
      task.currentStage = 'done';
    }
    task.endedAt = task.startedAt + sc.mockDurationMs;
    task.enter = false;
    task.logs.forEach(function (log, i) {
      log.ts = fmtClock(task.startedAt + i * 620);
    });

    return { id: def.id, title: sc.title, createdAt: task.startedAt, tasks: [task], seeded: true };
  }

  /* ------------------------------------------------------------------
     Rendering — shell
     ------------------------------------------------------------------ */

  function render() {
    renderSessions();
    renderTopbar();
    renderRunBanner();
    renderStream();
    syncComposer();
  }

  function renderSessions() {
    var list = els.sessionList;
    var q = state.ui.sessionQuery.trim().toLowerCase();
    var sessions = state.sessions.filter(function (s) {
      if (!q) return true;
      var last = s.tasks[s.tasks.length - 1];
      var repo = last ? last.repo : '';
      return s.title.toLowerCase().indexOf(q) !== -1 || repo.toLowerCase().indexOf(q) !== -1;
    });

    els.sessionCount.textContent = String(state.sessions.length);

    if (!sessions.length) {
      list.innerHTML = '<div class="session-empty">' + (state.sessions.length ? '没有匹配的会话' : '暂无会话') + '</div>';
      return;
    }

    list.innerHTML = sessions
      .map(function (s) {
        var last = s.tasks[s.tasks.length - 1];
        var status = last ? last.status : 'idle';
        var time = fmtTime(last ? last.startedAt : s.createdAt);
        var repo = last ? Api.shortRepo(last.repo) : '未选择仓库';
        var active = s.id === state.activeSessionId ? ' active' : '';
        var demo = s.seeded ? '<span class="session-badge">演示</span>' : '';
        return (
          '<div class="session-item' + active + '" data-session="' + s.id + '" role="button" tabindex="0">' +
          '<span class="session-dot ' + status + '"></span>' +
          '<div class="session-main">' +
          '<div class="session-title">' + esc(s.title) + '</div>' +
          '<div class="session-meta">' + demo + '<span class="repo">' + esc(repo) + '</span><span class="dot-sep">·</span><span>' + time + '</span></div>' +
          '</div>' +
          '<button class="session-delete" data-delete-session="' + s.id + '" aria-label="删除会话" title="删除会话">' + icon('trash', 11) + '</button>' +
          '</div>'
        );
      })
      .join('');
  }

  function renderTopbar() {
    var s = activeSession();
    els.crumb.textContent = s ? s.title : '新会话';
  }

  function renderRunBanner() {
    if (!els.runBanner) return;

    var task = state.runningTaskId ? findTask(state.runningTaskId) : null;
    var session = task ? findSessionOfTask(task.id) : null;
    if (!task || !session || session.id === state.activeSessionId) {
      els.runBanner.hidden = true;
      return;
    }

    var stage = null;
    for (var i = 0; i < STAGES.length; i += 1) {
      if (STAGES[i].key === task.currentStage) stage = STAGES[i];
    }
    var st = task.stageStates[task.currentStage];
    var message = st && st.message ? st.message : '准备中…';

    if (!els.runBanner.querySelector('.run-banner-btn')) {
      els.runBanner.innerHTML =
        '<button type="button" class="run-banner-btn" data-action="goto-running-task">' +
        '<span class="spinner small"></span>' +
        '<span class="run-banner-text"></span>' +
        '<span class="run-banner-cta">返回任务' + icon('chevron-right', 12) + '</span>' +
        '</button>';
    }
    els.runBanner.hidden = false;
    var text = els.runBanner.querySelector('.run-banner-text');
    if (text) {
      text.innerHTML = '会话「<b>' + esc(session.title) + '</b>」有任务运行中 · ' +
        (stage ? esc(stage.agent) + ' · ' : '') + esc(message);
    }
  }

  function gotoRunningTask() {
    if (!state.runningTaskId) return;
    var task = findTask(state.runningTaskId);
    var session = task ? findSessionOfTask(task.id) : null;
    if (!session) return;

    state.activeSessionId = session.id;
    state.scrollTargetTaskId = task.id;
    state.autoFollow = true;
    closeSidebar();
    render();
  }

  function notifyTaskEnd(task) {
    var session = findSessionOfTask(task.id);
    if (!session || session.id === state.activeSessionId) return;

    if (task.status === 'done') {
      toast('任务已完成 · ' + session.title, 'success');
    } else if (task.status === 'failed') {
      var reason = task.failure && task.failure.reason ? task.failure.reason : '未知错误';
      toast('任务失败 · ' + session.title + '：' + reason, 'error');
    }
  }

  function renderStream() {
    var stream = els.stream;
    var session = activeSession();
    var isEmpty = !session || !session.tasks.length;
    var prevScroll = stream.scrollTop;
    var html = '';

    if (isEmpty) {
      html = renderHero();
    } else {
      html =
        '<div class="stream-inner">' +
        session.tasks
          .map(function (task, index) {
            return renderTask(task, index);
          })
          .join('') +
        '</div>';
    }

    if (stream.innerHTML !== html) {
      if (isEmpty) {
        if (!stream.querySelector('.hero')) stream.innerHTML = html;
      } else {
        stream.innerHTML = html;
      }
    }

    window.requestAnimationFrame(function () {
      if (isEmpty) {
        state.scrollTargetTaskId = null;
        stream.scrollTop = 0;
        return;
      }
      var target = state.scrollTargetTaskId;
      if (target) {
        var el = stream.querySelector('[data-task="' + target + '"]');
        if (el) {
          var offset = el.getBoundingClientRect().top - stream.getBoundingClientRect().top + stream.scrollTop - 10;
          stream.scrollTop = Math.max(0, offset);
        }
        state.scrollTargetTaskId = null;
        return;
      }
      if (state.autoFollow) {
        stream.scrollTop = stream.scrollHeight;
      } else {
        stream.scrollTop = prevScroll;
      }
    });
  }

  /* ------------------------------------------------------------------
     Rendering — hero
     ------------------------------------------------------------------ */

  function renderHero() {
    var agents = AGENTS.map(function (a) {
      return (
        '<div class="agent-node">' +
        '<div class="agent-node-icon">' + icon(a.icon, 17) + '</div>' +
        '<div class="agent-node-cn">' + a.cn + '</div>' +
        '<div class="agent-node-en">' + a.en + '</div>' +
        '<div class="agent-node-desc">' + a.desc + '</div>' +
        '</div>'
      );
    }).join('');

    var examples = DB.examples.map(function (ex, i) {
      return (
        '<button type="button" class="example-card" data-example="' + i + '">' +
        '<span class="example-tag"><span class="tag-dot"></span>' + esc(ex.tag) + '</span>' +
        '<div class="example-title">' + esc(ex.title) + '</div>' +
        '<div class="example-repo">' + esc(ex.repo.replace('https://', '')) + '</div>' +
        '<div class="example-req">' + esc(ex.requirement) + '</div>' +
        '<span class="example-arrow">' + icon('arrow-up-right', 14) + '</span>' +
        '</button>'
      );
    }).join('');

    return (
      '<div class="hero">' +
      '<div class="hero-eyebrow">MULTI-AGENT PIPELINE · 编码提效助手</div>' +
      '<h1 class="hero-title">一句话需求，交给<span class="hl">五个智能体</span>跑完闭环。</h1>' +
      '<p class="hero-desc">提交 GitHub 公开仓库与自然语言需求，系统自动完成 <code>定位上下文</code> → <code>生成补丁</code> → <code>容器验证</code> → <code>语义审查</code> → <code>diff 预览</code>。验证失败会回传日志重试，最多 3 轮。</p>' +
      '<div class="agent-flow">' + agents + '</div>' +
      '<div class="hero-examples">' + examples + '</div>' +
      '<div class="hero-note">点击示例即可填充输入 · 也可从左侧打开已完成的演示会话</div>' +
      '</div>'
    );
  }

  /* ------------------------------------------------------------------
     Rendering — task
     ------------------------------------------------------------------ */

  function renderedBefore(taskId) {
    return !!state.ui.animatedTasks[taskId];
  }

  function renderTask(task, index) {
    var running = task.status === 'running';
    var elapsed = (task.endedAt || Date.now()) - task.startedAt;
    var animate = task.enter && !renderedBefore(task.id);
    if (animate) state.ui.animatedTasks[task.id] = true;

    var timeHtml = running
      ? '<span class="task-elapsed" data-start-ts="' + task.startedAt + '">' + fmtDur(elapsed) + '</span>'
      : '<span class="task-elapsed">耗时 ' + fmtDur(elapsed) + '</span>';

    return (
      '<article class="task' + (animate ? ' enter' : '') + '" data-task="' + task.id + '">' +
      '<header class="task-head">' +
      '<div class="task-meta">' +
      '<span class="task-seq">TASK ' + pad(index + 1) + '</span>' +
      '<span class="status-pill ' + task.status + '">' + (STATUS_TEXT[task.status] || task.status) + '</span>' +
      (task.seeded ? '<span class="demo-pill" title="原型内置演示数据">演示数据</span>' : '') +
      '<span class="repo-chip" title="' + esc(task.repo) + '">' + icon('github', 11) + '<span>' + esc(Api.shortRepo(task.repo)) + '</span></span>' +
      '</div>' +
      '<div class="task-time">' + timeHtml + '<span class="task-clock">' + fmtTime(task.startedAt) + '</span></div>' +
      '</header>' +
      '<p class="task-req">' + esc(task.requirement) + '</p>' +
      renderRail(task) +
      renderLive(task) +
      '<div class="results">' +
      (task.taskCard ? renderPlan(task.taskCard) : '') +
      (task.context ? renderContext(task) : '') +
      (task.diffs.length ? renderDiffSection(task) : '') +
      (task.verifies.length ? renderVerifySection(task) : '') +
      (task.review ? renderReview(task.review) : '') +
      (task.failure ? renderFailure(task) : '') +
      '</div>' +
      (task.status === 'stopped' ? renderStoppedActions(task) : '') +
      renderLogs(task) +
      '</article>'
    );
  }

  function renderRail(task) {
    var steps = STAGES.map(function (stage) {
      var st = task.stageStates[stage.key];
      var status = st ? st.status : 'pending';
      var badge = '';

      if (stage.key === 'coding' && task.diffs.length > 1) {
        badge = '<span class="rail-badge">×' + task.diffs.length + '</span>';
      }

      return (
        '<li class="rail-step ' + status + '" title="' + stage.agent + '">' +
        '<span class="rail-node">' + icon(stage.icon, 13) + badge + '</span>' +
        '<span class="rail-label">' + stage.label + '</span>' +
        '<span class="rail-sub">' + stage.sub + '</span>' +
        '</li>'
      );
    }).join('');

    return '<ol class="rail">' + steps + '</ol>';
  }

  function renderLive(task) {
    if (task.status === 'running') {
      var st = task.stageStates[task.currentStage];
      var stage = null;
      for (var i = 0; i < STAGES.length; i += 1) {
        if (STAGES[i].key === task.currentStage) stage = STAGES[i];
      }
      var round = st && st.round ? '第 ' + st.round + ' 轮' : 'SSE';
      return (
        '<div class="live-line">' +
        '<span class="spinner"></span>' +
        '<span class="live-text" title="' + esc(st ? st.message : '') + '">' +
        (stage ? stage.agent + ' · ' : '') + esc(st ? st.message : '准备中…') +
        '</span>' +
        '<span class="live-extra">' + round + '</span>' +
        '</div>'
      );
    }

    if (task.status === 'done') {
      var lastVerify = task.verifies[task.verifies.length - 1];
      var tag = lastVerify ? ' · 验证 ' + lastVerify.status + (lastVerify.degraded ? '（降级）' : '') : '';
      return (
        '<div class="live-line is-done">' +
        '<span class="live-icon">' + icon('check-circle', 13) + '</span>' +
        '<span class="live-text">任务完成 · 总耗时 ' + fmtDur(task.endedAt - task.startedAt) + tag + '</span>' +
        '</div>'
      );
    }

    if (task.status === 'failed') {
      return (
        '<div class="live-line is-failed">' +
        '<span class="live-icon">' + icon('alert-triangle', 13) + '</span>' +
        '<span class="live-text" title="' + esc(task.failure ? task.failure.reason : '') + '">任务失败 · ' + esc(task.failure ? task.failure.reason : '未知错误') + '</span>' +
        '</div>'
      );
    }

    if (task.status === 'stopped') {
      return (
        '<div class="live-line is-stopped">' +
        '<span class="live-icon">' + icon('square', 12) + '</span>' +
        '<span class="live-text">任务已停止 · 已产生的中间结果保留在下方</span>' +
        '</div>'
      );
    }

    return '';
  }

  function renderPlan(card) {
    var constraints = (card.constraints || []).map(function (x) {
      return '<li>' + esc(x) + '</li>';
    }).join('');
    var acceptance = (card.acceptance || []).map(function (x) {
      return '<li>' + esc(x) + '</li>';
    }).join('');

    return (
      '<section class="section">' +
      '<div class="section-head"><div class="section-title"><span class="s-idx">01</span>' + icon('route', 13) + '任务卡<span class="s-note">Orchestrator</span></div></div>' +
      '<div class="plan-card">' +
      '<p class="plan-goal"><b>目标</b> · ' + esc(card.goal) + '</p>' +
      '<div class="plan-grid">' +
      '<div class="plan-col"><dt>约束</dt><ul>' + constraints + '</ul></div>' +
      '<div class="plan-col"><dt>验收建议</dt><ul>' + acceptance + '</ul></div>' +
      '</div>' +
      '</div>' +
      '</section>'
    );
  }

  function renderContext(task) {
    var ctx = task.context;
    var files = ctx.files || [];
    var chips = files.map(function (f) {
      return (
        '<span class="file-chip">' + icon('file-code', 10) + esc(f.path) +
        '<em>' + esc(f.ranges) + '</em>' +
        '<span class="role-tag">' + esc(f.role) + '</span></span>'
      );
    }).join('');

    var testFiles = (ctx.testFiles || []).length
      ? ' · 测试 ' + esc((ctx.testFiles || []).join(', '))
      : ' · 未发现测试文件';

    return (
      '<section class="section">' +
      '<div class="section-head"><div class="section-title"><span class="s-idx">02</span>' + icon('search', 13) + '上下文包<span class="s-note">' + files.length + ' 个文件 · 带行号</span></div></div>' +
      '<div class="context-box">' +
      '<div class="context-top"><span>Context Builder 定位结果</span><span class="ctx-count">上限 ' + task.configSnapshot.maxContextFiles + ' 文件</span></div>' +
      '<div class="file-chips">' + chips + '</div>' +
      '<div class="callgraph">调用链 <b>' + esc(ctx.callGraph) + '</b>' + testFiles + '</div>' +
      '</div>' +
      '</section>'
    );
  }

  /* ------------------------------------------------------------------
     Diff parsing / rendering
     ------------------------------------------------------------------ */

  function splitDiff(raw) {
    var parts = raw.split(/^diff --git /m).filter(Boolean);
    return parts.map(function (part) {
      var full = 'diff --git ' + part;
      var firstLine = part.split('\n')[0];
      var m = firstLine.match(/^a\/(.+?) b\/(.+)$/);
      var path = m ? m[2].trim() : 'unknown';
      var lines = parseUnified(full);
      var additions = 0;
      var deletions = 0;
      lines.forEach(function (l) {
        if (l.type === 'add') additions += 1;
        if (l.type === 'del') deletions += 1;
      });
      return { path: path, lines: lines, additions: additions, deletions: deletions };
    });
  }

  function parseUnified(text) {
    var out = [];
    var oldNo = 0;
    var newNo = 0;

    text.split('\n').forEach(function (raw) {
      if (/^(diff --git|index |--- |\+\+\+ |new file mode|deleted file mode|similarity index|rename )/.test(raw)) {
        return;
      }
      if (raw.indexOf('@@') === 0) {
        var m = raw.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
        if (m) {
          oldNo = parseInt(m[1], 10);
          newNo = parseInt(m[2], 10);
        }
        out.push({ type: 'hunk', text: raw });
        return;
      }
      if (raw.charAt(0) === '+') {
        out.push({ type: 'add', old: null, new: newNo, text: raw.slice(1) });
        newNo += 1;
        return;
      }
      if (raw.charAt(0) === '-') {
        out.push({ type: 'del', old: oldNo, new: null, text: raw.slice(1) });
        oldNo += 1;
        return;
      }
      if (raw.charAt(0) === ' ') {
        out.push({ type: 'ctx', old: oldNo, new: newNo, text: raw.slice(1) });
        oldNo += 1;
        newNo += 1;
        return;
      }
      if (!raw.length) return;
      out.push({ type: 'ctx', old: oldNo, new: newNo, text: raw });
      oldNo += 1;
      newNo += 1;
    });

    return out;
  }

  function selectedDiff(task) {
    var rounds = task.diffs.map(function (d) {
      return d.round;
    });
    var round = state.ui.diffRound[task.id];
    if (round == null || rounds.indexOf(round) === -1) round = rounds[rounds.length - 1];
    for (var i = 0; i < task.diffs.length; i += 1) {
      if (task.diffs[i].round === round) return task.diffs[i];
    }
    return null;
  }

  function renderDiffSection(task) {
    var rounds = task.diffs.map(function (d) {
      return d.round;
    });
    var diff = selectedDiff(task);
    if (!diff) return '';

    var files = splitDiff(diff.raw);
    var totalAdd = 0;
    var totalDel = 0;
    files.forEach(function (f) {
      totalAdd += f.additions;
      totalDel += f.deletions;
    });

    var tabs = rounds.length > 1
      ? '<div class="seg">' + rounds.map(function (r) {
          return '<button class="seg-btn' + (r === diff.round ? ' active' : '') + '" data-diff-round="' + task.id + '" data-round="' + r + '">第 ' + r + ' 轮</button>';
        }).join('') + '</div>'
      : '';

    return (
      '<section class="section">' +
      '<div class="section-head">' +
      '<div class="section-title"><span class="s-idx">03</span>' + icon('file-code', 13) + '补丁预览<span class="s-note">unified diff</span></div>' +
      '<div class="section-tools">' + tabs +
      '<button class="tool-btn" data-copy-diff="' + task.id + '">' + icon('copy', 11) + '复制</button>' +
      '</div></div>' +
      '<div class="diff-card">' +
      '<div class="diff-toolbar">' +
      '<span class="diff-toolbar-label">' + files.length + ' 个文件 · <span class="stat-add">+' + totalAdd + '</span> <span class="stat-del">−' + totalDel + '</span></span>' +
      '<span class="diff-toolbar-label">' + (rounds.length > 1 ? (diff.round === rounds[rounds.length - 1] ? '最终补丁' : '历史补丁') : '已应用') + '</span>' +
      '</div>' +
      '<div class="diff-files">' + files.map(function (f) {
        return renderDiffFile(task, f, diff.round);
      }).join('') + '</div>' +
      '</div>' +
      '</section>'
    );
  }

  function renderDiffFile(task, file, round) {
    var key = task.id + '::' + round + '::' + file.path;
    var open = !state.ui.closedFiles[key];

    var lines = file.lines.map(function (line) {
      if (line.type === 'hunk') {
        return '<div class="diff-line hunk"><span class="ln"></span><span class="ln"></span><span class="code">' + esc(line.text) + '</span></div>';
      }
      var sign = line.type === 'add' ? '+' : line.type === 'del' ? '-' : ' ';
      var oldNo = line.old == null ? '' : line.old;
      var newNo = line.new == null ? '' : line.new;
      return (
        '<div class="diff-line ' + line.type + '">' +
        '<span class="ln">' + oldNo + '</span>' +
        '<span class="ln">' + newNo + '</span>' +
        '<span class="code">' + esc(sign + line.text) + '</span>' +
        '</div>'
      );
    }).join('');

    return (
      '<div class="diff-file">' +
      '<button class="diff-file-head" data-toggle-file="' + key + '">' +
      '<span class="chev' + (open ? ' open' : '') + '">' + icon('chevron-right', 12) + '</span>' +
      icon('file-code', 12, 'file-ico') +
      '<span class="file-path">' + esc(file.path) + '</span>' +
      '<span class="diff-stat"><span class="stat-add">+' + file.additions + '</span><span class="stat-del">−' + file.deletions + '</span></span>' +
      '</button>' +
      '<div class="diff-body"' + (open ? '' : ' hidden') + '>' + lines + '</div>' +
      '</div>'
    );
  }

  /* ------------------------------------------------------------------
     Verification / review / failure rendering
     ------------------------------------------------------------------ */

  function selectedVerify(task) {
    var rounds = task.verifies.map(function (v) {
      return v.round;
    });
    var round = state.ui.verifyRound[task.id];
    if (round == null || rounds.indexOf(round) === -1) round = rounds[rounds.length - 1];
    for (var i = 0; i < task.verifies.length; i += 1) {
      if (task.verifies[i].round === round) return task.verifies[i];
    }
    return null;
  }

  function renderVerifySection(task) {
    var rounds = task.verifies.map(function (v) {
      return v.round;
    });
    var v = selectedVerify(task);
    if (!v) return '';

    var pillClass = v.status === 'PASS' ? (v.degraded ? 'degraded' : 'pass') : v.status === 'FAIL' ? 'fail' : 'infra';
    var pillText = v.status === 'PASS' ? (v.degraded ? 'PASS · 降级' : 'PASS') : v.status;

    var tabs = rounds.length > 1
      ? '<div class="seg">' + rounds.map(function (r) {
          var item = null;
          for (var i = 0; i < task.verifies.length; i += 1) {
            if (task.verifies[i].round === r) item = task.verifies[i];
          }
          return '<button class="seg-btn' + (r === v.round ? ' active' : '') + '" data-verify-round="' + task.id + '" data-round="' + r + '">第 ' + r + ' 轮 ' + (item ? item.status : '') + '</button>';
        }).join('') + '</div>'
      : '';

    var warnings = '';
    if (v.note) {
      warnings += '<div class="warn-strip">' + icon('alert-triangle', 12) + '<span>' + esc(v.note) + '</span></div>';
    }
    if (v.status === 'INFRA_ERROR') {
      warnings += '<div class="warn-strip">' + icon('alert-circle', 12) + '<span>环境错误（INFRA_ERROR）不计入代码失败，请检查依赖 / 镜像可用性后再重试。</span></div>';
    }

    return (
      '<section class="section">' +
      '<div class="section-head">' +
      '<div class="section-title"><span class="s-idx">04</span>' + icon('flask', 13) + '容器化验证<span class="s-note">' + esc(v.image) + ' · 网络' + esc(v.network) + '</span></div>' +
      '<div class="section-tools">' + tabs + '</div>' +
      '</div>' +
      '<div class="verify-card">' +
      '<div class="card-head">' +
      '<span class="pill ' + pillClass + '">' + pillText + '</span>' +
      '<span class="env-tag">exit ' + v.exit_code + ' · ' + fmtDur(v.duration_ms) + '</span>' +
      '<span class="spacer"></span>' +
      '<span class="env-tag">第 ' + v.round + ' / ' + task.configSnapshot.maxRetry + ' 轮</span>' +
      '</div>' +
      '<div class="verify-kvs">' +
      '<div class="kv"><span>命令</span><code title="' + esc(v.cmd) + '">' + esc(v.cmd) + '</code></div>' +
      '<div class="kv"><span>退出码</span><code>' + v.exit_code + '</code></div>' +
      '<div class="kv"><span>耗时</span><code>' + fmtDur(v.duration_ms) + '</code></div>' +
      '<div class="kv"><span>容器</span><code>' + esc(v.image) + '</code></div>' +
      '</div>' +
      warnings +
      '<div class="console-head"><span>' + (v.stderr ? 'stderr tail' : 'stdout tail') + '</span><button class="copy-mini" data-copy-verify="' + task.id + '">' + icon('copy', 10) + 'copy</button></div>' +
      '<pre class="console">' + renderConsole(v) + '</pre>' +
      '</div>' +
      '</section>'
    );
  }

  function renderConsole(v) {
    var text = [v.stdout, v.stderr].filter(Boolean).join('\n');
    if (!text) return '(no output)';
    return text.split('\n').map(function (line) {
      var cls = '';
      if (/FAILED|ERROR|Error|failed|失败/.test(line)) cls = 'err-line';
      else if (/passed|PASS|通过|成功/.test(line)) cls = 'ok-line';
      return '<span class="' + cls + '">' + (esc(line) || ' ') + '</span>';
    }).join('\n');
  }

  function renderReview(review) {
    var issues = review.issues || [];
    var body;

    if (issues.length) {
      body = '<div class="issues">' + issues.map(function (issue) {
        var sev = issue.severity || 'low';
        return (
          '<div class="issue ' + sev + '">' +
          '<span class="sev ' + sev + '">' + (SEV_LABEL[sev] || sev) + '</span>' +
          '<div class="issue-body">' +
          '<div class="issue-file">' + esc(issue.file) + '<span class="line">:' + issue.line + '</span></div>' +
          '<div class="issue-msg">' + esc(issue.message) + '</div>' +
          (issue.suggestion ? '<div class="issue-sug">' + icon('arrow-up-right', 10) + '<span>' + esc(issue.suggestion) + '</span></div>' : '') +
          '</div>' +
          '</div>'
        );
      }).join('') + '</div>';
    } else {
      body = '<div class="review-empty">' + icon('check-circle', 15) + '<span>未发现问题 · 改动符合仓库风格与边界预期</span></div>';
    }

    return (
      '<section class="section">' +
      '<div class="section-head">' +
      '<div class="section-title"><span class="s-idx">05</span>' + icon('shield', 13) + '审查报告<span class="s-note">LLM 语义审查</span></div>' +
      '<span class="pill ' + (issues.length ? 'infra' : 'pass') + '">' + (issues.length ? issues.length + ' 项建议' : '未发现问题') + '</span>' +
      '</div>' +
      '<div class="review-card">' +
      '<div class="review-summary">' + esc(review.summary) + '</div>' +
      body +
      '</div>' +
      '</section>'
    );
  }

  function renderFailure(task) {
    var f = task.failure;
    if (!f) return '';

    var stageLabel = f.stageLabel;
    if (!stageLabel) {
      for (var i = 0; i < STAGES.length; i += 1) {
        if (STAGES[i].key === f.stage) stageLabel = STAGES[i].label;
      }
    }
    stageLabel = stageLabel || f.stage || '未知';

    return (
      '<section class="failure-card">' +
      '<div class="failure-head">' + icon('alert-triangle', 14) + '任务失败 · ' + esc(stageLabel) + '阶段</div>' +
      '<p class="failure-reason">' + esc(f.reason) + '</p>' +
      '<div class="failure-meta"><span>失败阶段：' + esc(f.stage) + '</span><span>编码轮次：' + task.diffs.length + '</span><span>失败时间：' + fmtClock(task.endedAt) + '</span></div>' +
      (f.lastLog ? '<div class="console-head"><span>最后一轮日志</span></div><pre class="console">' + esc(f.lastLog) + '</pre>' : '') +
      '<div class="failure-actions"><button class="rerun-btn" data-rerun="' + task.id + '">' + icon('refresh', 12) + '重新运行</button></div>' +
      '</section>'
    );
  }

  function renderStoppedActions(task) {
    return (
      '<div class="failure-actions stopped-actions">' +
      '<button class="rerun-btn is-neutral" data-rerun="' + task.id + '">' + icon('refresh', 12) + '重新运行</button>' +
      '</div>'
    );
  }

  function renderLogs(task) {
    if (!task.logs.length) return '';
    var open = !!state.ui.logsOpen[task.id];

    return (
      '<button class="log-toggle" data-toggle-log="' + task.id + '">' +
      icon('terminal', 11) + '运行日志<span class="s-note">' + task.logs.length + '</span>' +
      '<span class="chev' + (open ? ' open' : '') + '">' + icon('chevron-right', 11) + '</span>' +
      '</button>' +
      (open
        ? '<div class="log-panel">' + task.logs.map(function (log) {
            return (
              '<div class="log-row ' + (log.level === 'err' ? 'err' : log.level === 'ok' ? 'ok' : '') + '">' +
              '<span class="log-ts">' + log.ts + '</span>' +
              '<span class="log-stage">' + esc(log.stage) + '</span>' +
              '<span class="log-msg">' + esc(log.message) + '</span>' +
              '</div>'
            );
          }).join('') + '</div>'
        : '')
    );
  }

  /* ------------------------------------------------------------------
     Composer / settings
     ------------------------------------------------------------------ */

  function buildScenarioChips() {
    els.scenarioPicker.innerHTML = DB.scenarioOptions.map(function (o) {
      return '<button type="button" class="scenario-chip' + (o.key === state.draft.scenario ? ' active' : '') + '" data-scenario="' + o.key + '">' + esc(o.label) + '</button>';
    }).join('');
  }

  function syncComposer() {
    var running = !!state.runningTaskId;
    var runningTask = running ? findTask(state.runningTaskId) : null;
    var runningSession = runningTask ? findSessionOfTask(runningTask.id) : null;
    var background = !!(runningTask && runningSession && runningSession.id !== state.activeSessionId);

    els.runBtn.disabled = running;
    els.stopBtn.hidden = !running;
    if (els.composerLock) els.composerLock.hidden = !background;

    var chips = els.scenarioPicker.querySelectorAll('.scenario-chip');
    for (var i = 0; i < chips.length; i += 1) {
      chips[i].classList.toggle('active', chips[i].getAttribute('data-scenario') === state.draft.scenario);
    }
  }

  function updateCharCount() {
    var len = els.reqInput.value.length;
    els.charCount.textContent = len + ' / 2000';
    els.charCount.classList.toggle('near', len > 1800);
  }

  function autoGrow() {
    els.reqInput.style.height = 'auto';
    els.reqInput.style.height = Math.min(120, Math.max(44, els.reqInput.scrollHeight)) + 'px';
  }

  function updateRepoState() {
    var val = els.repoInput.value.trim();
    var err = val ? Api.validateRepo(val) : '';

    els.repoValid.innerHTML = val && !err ? icon('check', 13) : '';
    els.repoError.hidden = !err;
    els.repoError.textContent = err || '';
    els.composer.classList.toggle('invalid', !!err);
    return err;
  }

  function useExample(index) {
    var ex = DB.examples[index];
    if (!ex) return;
    state.draft.scenario = ex.scenario;
    els.repoInput.value = ex.repo;
    els.reqInput.value = ex.requirement;
    state.draft.repo = ex.repo;
    state.draft.requirement = ex.requirement;
    updateRepoState();
    updateCharCount();
    autoGrow();
    syncComposer();
    els.reqInput.focus();
    toast('示例已填入，可直接启动任务', 'success');
  }

  function handleSubmit(e) {
    e.preventDefault();

    if (state.runningTaskId) {
      toast('已有任务在运行，请等待完成或先停止', 'error');
      return;
    }

    var repo = els.repoInput.value.trim();
    var requirement = els.reqInput.value.trim();
    var repoError = Api.validateRepo(repo);

    if (repoError) {
      updateRepoState();
      els.repoInput.focus();
      toast(repoError, 'error');
      return;
    }
    if (!requirement) {
      els.reqInput.focus();
      toast('请先描述你要完成的改动', 'error');
      return;
    }

    var session = activeSession();
    if (!session) {
      session = { id: uid('sess'), title: '新会话', createdAt: Date.now(), tasks: [] };
      state.sessions.unshift(session);
      state.activeSessionId = session.id;
    }

    var scenarioKey = Api.pickScenario(state.draft.scenario, requirement);
    var scenario = DB.scenarios[scenarioKey];

    if (!session.tasks.length) {
      var t = requirement.replace(/\s+/g, ' ');
      session.title = t.length > 24 ? t.slice(0, 24) + '…' : t;
    }

    var task = createTask(scenario, repo, requirement);
    session.tasks.push(task);
    state.autoFollow = true;
    state.scrollTargetTaskId = null;

    els.reqInput.value = '';
    state.draft.requirement = '';
    updateCharCount();
    autoGrow();

    startRun(task, scenario);
    toast('任务已启动 · ' + scenario.label, 'success');
  }

  function startRun(task, scenario) {
    var token = { cancelled: false };
    state.runningTaskId = task.id;
    state.runToken = token;

    render();

    Api.runTaskStream({
      scenario: scenario,
      token: token,
      onEvent: function (ev) {
        if (token.cancelled) return;
        var wasRunning = task.status === 'running';
        applyEvent(task, ev, scenario);
        if (wasRunning && task.status !== 'running') notifyTaskEnd(task);
        render();
      }
    }).then(function (result) {
      if (result && result.cancelled) return;
      if (task.status === 'running') {
        // 事件流提前结束：显式标记失败，不伪造成功
        task.failure = {
          stage: task.currentStage || 'cloning',
          reason: '事件流提前结束，未收到完成事件。',
          lastLog: 'stream closed unexpectedly'
        };
        task.status = 'failed';
        task.endedAt = Date.now();
        addLog(task, task.currentStage, 'err', '事件流提前结束，未收到完成事件');
        finishTask(task);
        notifyTaskEnd(task);
        render();
      }
    }).catch(function (err) {
      task.failure = {
        stage: task.currentStage || 'cloning',
        reason: '前端模拟流异常：' + (err && err.message ? err.message : String(err)),
        lastLog: ''
      };
      task.status = 'failed';
      task.endedAt = Date.now();
      finishTask(task);
      var session = findSessionOfTask(task.id);
      if (!session || session.id === state.activeSessionId) {
        toast('任务异常终止', 'error');
      } else {
        notifyTaskEnd(task);
      }
      render();
    });
  }

  function stopRun() {
    if (!state.runningTaskId) return;
    var task = findTask(state.runningTaskId);
    if (!task) return;

    if (state.runToken) state.runToken.cancelled = true;

    var stageKey = task.currentStage || 'cloning';
    task.stageStates[stageKey] = Object.assign({}, task.stageStates[stageKey] || {}, {
      status: 'stopped',
      message: '用户已停止任务'
    });
    task.status = 'stopped';
    task.endedAt = Date.now();
    addLog(task, stageKey, 'err', '用户已停止任务');
    finishTask(task);
    render();
    toast('任务已停止');
  }

  function rerunTask(taskId) {
    if (state.runningTaskId) {
      toast('已有任务在运行，请等待完成或先停止', 'error');
      return;
    }
    var task = findTask(taskId);
    var session = findSessionOfTask(taskId);
    if (!task || !session) return;

    var scenario = DB.scenarios[task.scenarioKey];
    var next = createTask(scenario, task.repo, task.requirement);
    session.tasks.push(next);
    state.autoFollow = true;
    state.scrollTargetTaskId = null;

    startRun(next, scenario);
    toast('已重新运行', 'success');
  }

  function activateEmptySession(session, message, resetDraft) {
    state.activeSessionId = session.id;
    state.scrollTargetTaskId = null;
    state.autoFollow = false;
    state.ui.sessionQuery = '';
    els.sessionSearch.value = '';

    if (resetDraft) {
      state.draft = { repo: '', requirement: '', scenario: 'auto' };
      els.repoInput.value = '';
      els.reqInput.value = '';
      updateRepoState();
      updateCharCount();
      autoGrow();
    }

    closeSidebar();
    render();
    var item = els.sessionList.querySelector('[data-session="' + session.id + '"]');
    if (item && item.scrollIntoView) item.scrollIntoView({ block: 'nearest' });
    window.setTimeout(function () {
      els.repoInput.focus();
    }, 60);
    toast(message);
  }

  function newSession() {
    var current = activeSession();
    if (current && current.tasks.length === 0) {
      closeSidebar();
      els.repoInput.focus();
      toast('当前已是空白会话');
      return;
    }

    var empty = null;
    for (var i = 0; i < state.sessions.length; i += 1) {
      if (!state.sessions[i].tasks.length) {
        empty = state.sessions[i];
        break;
      }
    }

    if (empty) {
      activateEmptySession(
        empty,
        state.runningTaskId
          ? '已切换到空白会话；后台任务完成或停止后可启动新任务'
          : '已切换到已有空白会话',
        false
      );
      return;
    }

    var session = { id: uid('sess'), title: '新会话', createdAt: Date.now(), tasks: [] };
    state.sessions.unshift(session);
    activateEmptySession(
      session,
      state.runningTaskId ? '已新建会话；后台任务完成或停止后可启动新任务' : '已新建会话',
      true
    );
  }

  function selectSession(id) {
    var session = null;
    for (var i = 0; i < state.sessions.length; i += 1) {
      if (state.sessions[i].id === id) session = state.sessions[i];
    }
    if (!session) return;

    state.activeSessionId = id;
    var last = session.tasks[session.tasks.length - 1];
    state.scrollTargetTaskId = last ? last.id : null;
    state.autoFollow = false;
    closeSidebar();
    render();
  }

  function deleteSession(id) {
    var index = -1;
    for (var i = 0; i < state.sessions.length; i += 1) {
      if (state.sessions[i].id === id) index = i;
    }
    if (index < 0) return;

    var session = state.sessions[index];
    var hasRunning = session.tasks.some(function (t) {
      return t.id === state.runningTaskId;
    });
    if (hasRunning) {
      if (state.runToken) state.runToken.cancelled = true;
      state.runningTaskId = null;
      state.runToken = null;
    }

    state.sessions.splice(index, 1);
    if (state.activeSessionId === id) {
      state.activeSessionId = state.sessions.length ? state.sessions[0].id : null;
      state.autoFollow = false;
      state.scrollTargetTaskId = null;
    }
    render();
    toast(hasRunning ? '会话已删除，运行中的任务已取消' : '会话已删除');
  }

  function requestDeleteSession(id) {
    var session = null;
    for (var i = 0; i < state.sessions.length; i += 1) {
      if (state.sessions[i].id === id) session = state.sessions[i];
    }
    if (!session) return;

    state.ui.settingsOpen = false;
    state.ui.confirmDeleteId = id;
    els.modalRoot.innerHTML = renderDeleteConfirm(session);
    var cancel = els.modalRoot.querySelector('.modal-foot .btn-ghost');
    if (cancel) cancel.focus();
  }

  function renderDeleteConfirm(session) {
    var hasRunning = session.tasks.some(function (t) {
      return t.id === state.runningTaskId;
    });
    var count = session.tasks.length;

    return (
      '<div class="modal-scrim" data-action="cancel-delete">' +
      '<div class="modal confirm-modal" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-desc">' +
      '<div class="modal-head">' +
      '<div><div class="modal-title" id="confirm-title">删除会话</div>' +
      '<div class="modal-sub">此操作不可撤销</div></div>' +
      '<button class="icon-btn" data-action="cancel-delete" aria-label="关闭">' + icon('x', 16) + '</button>' +
      '</div>' +
      '<div class="confirm-body" id="confirm-desc">' +
      '<p>确定删除会话「<b>' + esc(session.title) + '</b>」吗？该会话下的 ' + count + ' 个任务及相关 diff、日志将一并移除。</p>' +
      (hasRunning ? '<p class="confirm-warn">' + icon('alert-triangle', 13) + '<span>该会话有任务正在运行，删除后任务会立即停止。</span></p>' : '') +
      '</div>' +
      '<div class="modal-foot">' +
      '<button type="button" class="btn-ghost" data-action="cancel-delete">取消</button>' +
      '<button type="button" class="btn-danger" data-action="confirm-delete">删除会话</button>' +
      '</div>' +
      '</div></div>'
    );
  }

  function closeDeleteConfirm() {
    var id = state.ui.confirmDeleteId;
    state.ui.confirmDeleteId = null;
    els.modalRoot.innerHTML = '';
    if (!id) return;
    var item = els.sessionList.querySelector('[data-session="' + id + '"]');
    if (item) item.focus();
  }

  function confirmDeleteSession() {
    var id = state.ui.confirmDeleteId;
    state.ui.confirmDeleteId = null;
    els.modalRoot.innerHTML = '';
    if (id) deleteSession(id);

    var session = activeSession();
    var target = session ? els.sessionList.querySelector('[data-session="' + session.id + '"]') : null;
    if (target) target.focus();
    else if (els.repoInput) els.repoInput.focus();
  }

  function openSidebar() {
    document.body.classList.add('sidebar-open');
  }

  function closeSidebar() {
    document.body.classList.remove('sidebar-open');
  }

  function openSettings() {
    state.ui.confirmDeleteId = null;
    state.ui.settingsOpen = true;
    els.modalRoot.innerHTML = renderSettingsModal();
    var first = els.modalRoot.querySelector('input');
    if (first) first.focus();
    var form = $('settings-form');
    if (form) {
      form.addEventListener('submit', saveSettings);
      form.addEventListener('input', function (e) {
        var input = e.target;
        if (!input || input.tagName !== 'INPUT') return;
        if (input.value.trim() === '') return;
        var wrap = input.closest('.field');
        if (wrap) {
          wrap.classList.remove('invalid');
          input.removeAttribute('aria-invalid');
        }
      });
    }
  }

  function closeSettings() {
    state.ui.settingsOpen = false;
    els.modalRoot.innerHTML = '';
  }

  function field(name, env, label, value, min, max) {
    return (
      '<div class="field"><label for="cfg-' + name + '">' + label + ' · ' + env + '</label>' +
      '<input id="cfg-' + name + '" name="' + name + '" type="number" min="' + min + '" max="' + max + '" value="' + value + '" aria-describedby="cfg-' + name + '-error" />' +
      '<div class="field-error" id="cfg-' + name + '-error">输入不可为空</div>' +
      '</div>'
    );
  }

  function renderSettingsModal() {
    var c = state.config;
    return (
      '<div class="modal-scrim" data-action="close-settings">' +
      '<div class="modal" role="dialog" aria-modal="true" aria-labelledby="settings-title">' +
      '<div class="modal-head">' +
      '<div><div class="modal-title" id="settings-title">运行配置</div>' +
      '<div class="modal-sub">对应后端 .env 配置项 · 原型内仅影响展示与轮次标注</div></div>' +
      '<button class="icon-btn" data-action="close-settings" aria-label="关闭">' + icon('x', 16) + '</button>' +
      '</div>' +
      '<form id="settings-form">' +
      '<div class="modal-body">' +
      field('maxRetry', 'MAX_RETRY_ROUNDS', '最大重试轮次', c.maxRetry, 1, 5) +
      field('maxContextFiles', 'MAX_CONTEXT_FILES', '上下文文件上限', c.maxContextFiles, 5, 50) +
      field('cloneTimeout', 'CLONE_TIMEOUT_SEC', '克隆超时（秒）', c.cloneTimeout, 30, 600) +
      field('containerTimeout', 'CONTAINER_TIMEOUT_SEC', '容器执行超时（秒）', c.containerTimeout, 60, 1800) +
      field('taskTimeout', 'TASK_TIMEOUT_SEC', '单任务总超时（秒）', c.taskTimeout, 60, 3600) +
      '</div>' +
      '<div class="modal-note">真实实现中以上配置由后端读取 .env，并体现在 Orchestrator / Verifier 的限额里；本原型不会发起任何网络请求。</div>' +
      '<div class="modal-foot">' +
      '<button type="button" class="btn-ghost" data-action="close-settings">取消</button>' +
      '<button type="submit" class="btn-primary">保存配置</button>' +
      '</div>' +
      '</form>' +
      '</div>' +
      '</div>'
    );
  }

  function saveSettings(e) {
    e.preventDefault();
    var form = e.currentTarget;
    var inputs = [].slice.call(form.querySelectorAll('input'));
    var empty = [];

    inputs.forEach(function (input) {
      var wrap = input.closest('.field');
      var isEmpty = input.value.trim() === '';
      if (wrap) wrap.classList.toggle('invalid', isEmpty);
      if (isEmpty) {
        input.setAttribute('aria-invalid', 'true');
        empty.push(input);
      } else {
        input.removeAttribute('aria-invalid');
      }
    });

    if (empty.length) {
      empty[0].focus();
      toast('配置项不可为空，请填写后再保存', 'error');
      return;
    }

    function clamp(value, min, max, fallback) {
      var n = parseInt(value, 10);
      if (isNaN(n)) return fallback;
      return Math.min(max, Math.max(min, n));
    }

    state.config.maxRetry = clamp(form.elements.maxRetry.value, 1, 5, 3);
    state.config.maxContextFiles = clamp(form.elements.maxContextFiles.value, 5, 50, 20);
    state.config.cloneTimeout = clamp(form.elements.cloneTimeout.value, 30, 600, 120);
    state.config.containerTimeout = clamp(form.elements.containerTimeout.value, 60, 1800, 300);
    state.config.taskTimeout = clamp(form.elements.taskTimeout.value, 60, 3600, 900);

    closeSettings();
    render();
    toast('配置已更新（仅影响原型展示）', 'success');
  }

  /* ------------------------------------------------------------------
     Toast / clipboard
     ------------------------------------------------------------------ */

  function toast(message, type) {
    var el = document.createElement('div');
    el.className = 'toast ' + (type || '');
    var ic = type === 'error' ? 'alert-circle' : type === 'success' ? 'check-circle' : 'info';
    el.innerHTML = icon(ic, 13) + '<span>' + esc(message) + '</span>';
    els.toastLayer.appendChild(el);
    window.setTimeout(function () {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, 3200);
  }

  function copyText(text, okMessage) {
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand('copy');
        toast(okMessage, 'success');
      } catch (err) {
        toast('复制失败，请手动选择文本', 'error');
      }
      document.body.removeChild(ta);
    }

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        toast(okMessage, 'success');
      }).catch(fallback);
    } else {
      fallback();
    }
  }

  /* ------------------------------------------------------------------
     Events
     ------------------------------------------------------------------ */

  function onDocumentClick(e) {
    var deleteEl = e.target.closest('[data-delete-session]');
    if (deleteEl) {
      requestDeleteSession(deleteEl.getAttribute('data-delete-session'));
      return;
    }

    var actionEl = e.target.closest('[data-action]');
    if (actionEl) {
      var action = actionEl.getAttribute('data-action');
      if (
        actionEl.classList.contains('modal-scrim') &&
        e.target.closest('.modal') &&
        (action === 'close-settings' || action === 'cancel-delete')
      ) {
        return;
      }
      if (action === 'new-session') newSession();
      else if (action === 'open-sidebar') openSidebar();
      else if (action === 'close-sidebar') closeSidebar();
      else if (action === 'open-settings') openSettings();
      else if (action === 'close-settings') closeSettings();
      else if (action === 'cancel-delete') closeDeleteConfirm();
      else if (action === 'confirm-delete') confirmDeleteSession();
      else if (action === 'goto-running-task') gotoRunningTask();
      return;
    }

    var sessionEl = e.target.closest('[data-session]');
    if (sessionEl) {
      selectSession(sessionEl.getAttribute('data-session'));
      return;
    }

    var themeBtn = e.target.closest('[data-theme-set]');
    if (themeBtn) {
      applyTheme(themeBtn.getAttribute('data-theme-set'), true);
      return;
    }

    var exampleEl = e.target.closest('[data-example]');
    if (exampleEl) {
      useExample(Number(exampleEl.getAttribute('data-example')));
      return;
    }

    var chip = e.target.closest('[data-scenario]');
    if (chip) {
      state.draft.scenario = chip.getAttribute('data-scenario');
      syncComposer();
      return;
    }

    var logBtn = e.target.closest('[data-toggle-log]');
    if (logBtn) {
      var logId = logBtn.getAttribute('data-toggle-log');
      state.ui.logsOpen[logId] = !state.ui.logsOpen[logId];
      renderStream();
      return;
    }

    var fileBtn = e.target.closest('[data-toggle-file]');
    if (fileBtn) {
      var fileKey = fileBtn.getAttribute('data-toggle-file');
      state.ui.closedFiles[fileKey] = !state.ui.closedFiles[fileKey];
      renderStream();
      return;
    }

    var diffTab = e.target.closest('[data-diff-round]');
    if (diffTab) {
      state.ui.diffRound[diffTab.getAttribute('data-diff-round')] = Number(diffTab.getAttribute('data-round'));
      renderStream();
      return;
    }

    var verifyTab = e.target.closest('[data-verify-round]');
    if (verifyTab) {
      state.ui.verifyRound[verifyTab.getAttribute('data-verify-round')] = Number(verifyTab.getAttribute('data-round'));
      renderStream();
      return;
    }

    var copyDiff = e.target.closest('[data-copy-diff]');
    if (copyDiff) {
      var diffTask = findTask(copyDiff.getAttribute('data-copy-diff'));
      if (diffTask) {
        var d = selectedDiff(diffTask);
        if (d) copyText(d.raw, '已复制 diff');
      }
      return;
    }

    var copyVerify = e.target.closest('[data-copy-verify]');
    if (copyVerify) {
      var verifyTask = findTask(copyVerify.getAttribute('data-copy-verify'));
      if (verifyTask) {
        var v = selectedVerify(verifyTask);
        if (v) copyText([v.stdout, v.stderr].filter(Boolean).join('\n'), '已复制验证日志');
      }
      return;
    }

    var rerun = e.target.closest('[data-rerun]');
    if (rerun) {
      rerunTask(rerun.getAttribute('data-rerun'));
    }
  }

  function onKeydown(e) {
    if (e.key === 'Escape') {
      if (state.ui.confirmDeleteId) {
        closeDeleteConfirm();
        return;
      }
      if (state.ui.settingsOpen) {
        closeSettings();
        return;
      }
      if (document.body.classList.contains('sidebar-open')) closeSidebar();
      return;
    }

    if (state.ui.settingsOpen || state.ui.confirmDeleteId) return;

    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      if (!state.runningTaskId) {
        e.preventDefault();
        if (typeof els.composer.requestSubmit === 'function') els.composer.requestSubmit();
        else els.composer.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
      }
      return;
    }

    var key = e.key;
    var target = e.target;
    var tag = (target && target.tagName ? target.tagName : '').toLowerCase();
    var typing = tag === 'input' || tag === 'textarea' || (target && target.isContentEditable);

    if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && (key === 'n' || key === 'N')) {
      e.preventDefault();
      newSession();
      return;
    }

    if ((key === 'Enter' || key === ' ') && !typing) {
      var sessionEl = target.closest ? target.closest('[data-session]') : null;
      if (sessionEl && !(target.closest && target.closest('[data-delete-session]'))) {
        e.preventDefault();
        selectSession(sessionEl.getAttribute('data-session'));
      }
    }
  }

  function bindEvents() {
    document.addEventListener('click', onDocumentClick);
    document.addEventListener('keydown', onKeydown);

    els.composer.addEventListener('submit', handleSubmit);
    els.stopBtn.addEventListener('click', stopRun);

    els.repoInput.addEventListener('input', function () {
      state.draft.repo = els.repoInput.value;
      updateRepoState();
    });
    els.repoInput.addEventListener('blur', updateRepoState);

    els.reqInput.addEventListener('input', function () {
      state.draft.requirement = els.reqInput.value;
      updateCharCount();
      autoGrow();
    });

    els.sessionSearch.addEventListener('input', function () {
      state.ui.sessionQuery = els.sessionSearch.value;
      renderSessions();
    });

    els.stream.addEventListener('scroll', function () {
      var distance = els.stream.scrollHeight - els.stream.scrollTop - els.stream.clientHeight;
      state.autoFollow = distance < 60;
    });
  }

  /* ------------------------------------------------------------------
     Elapsed ticker
     ------------------------------------------------------------------ */

  function tickElapsed() {
    if (!state.runningTaskId) return;
    var nodes = document.querySelectorAll('[data-start-ts]');
    for (var i = 0; i < nodes.length; i += 1) {
      var start = Number(nodes[i].getAttribute('data-start-ts'));
      if (!isNaN(start)) nodes[i].textContent = fmtDur(Date.now() - start);
    }
  }

  /* ------------------------------------------------------------------
     Init
     ------------------------------------------------------------------ */

  function init() {
    els.stream = $('stream');
    els.runBanner = $('run-banner');
    els.sessionList = $('session-list');
    els.sessionCount = $('session-count');
    els.sessionSearch = $('session-search');
    els.crumb = $('crumb-session');
    els.composer = $('composer');
    els.repoInput = $('repo-input');
    els.repoValid = $('repo-valid');
    els.repoError = $('repo-error');
    els.reqInput = $('req-input');
    els.charCount = $('char-count');
    els.scenarioPicker = $('scenario-picker');
    els.runBtn = $('run-btn');
    els.stopBtn = $('stop-btn');
    els.composerLock = $('composer-lock');
    els.toastLayer = $('toast-layer');
    els.modalRoot = $('modal-root');
    els.themeSwitch = $('theme-switch');

    state.config = Object.assign({}, DB.configDefaults);
    initTheme();

    // 首个空白会话 + 三条已完成 / 失败的演示会话
    state.sessions.push({ id: 'current-session', title: '新会话', createdAt: Date.now(), tasks: [] });
    DB.seedDefs.forEach(function (def) {
      state.sessions.push(buildSeedSession(def));
    });
    state.activeSessionId = 'current-session';

    buildScenarioChips();
    bindEvents();
    render();
    window.setInterval(tickElapsed, 500);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
