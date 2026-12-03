/* ============================================================
   api.js — 前端服务桩（未来后端的契约形状）
   - 所有函数内部返回本地模拟数据，延迟、加载态与错误态均按真实接口设计
   - 后续接入真实后端时，只需替换实现，保持签名与返回结构不变
   ============================================================ */

window.Api = (function () {
  var REPO_RE = /^(?:https?:\/\/)?(?:www\.)?github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+?)\/?$/i;

  function delay(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  /**
   * 校验 GitHub 公开仓库地址。
   * TODO: replace with POST /api/repos/validate — request { repo_url }
   *       response { valid: boolean, repo: { owner, name, default_branch } | null, error: string | null }
   */
  function validateRepo(value) {
    var v = (value || '').trim();
    if (!v) return '请填写 GitHub 仓库地址';
    if (!REPO_RE.test(v)) return '仓库地址格式不正确，应为 https://github.com/owner/repo';
    return '';
  }

  function shortRepo(value) {
    var m = (value || '').trim().match(REPO_RE);
    return m ? m[1] + '/' + m[2] : value;
  }

  /**
   * 根据「自动匹配」或用户显式选择决定演示场景。
   * TODO: replace with backend intent routing（真实实现由 Orchestrator 解析需求后决定）
   */
  function pickScenario(key, requirement) {
    if (key && key !== 'auto') return key;
    var req = requirement || '';
    if (/降级|无测试|没有测试|静态检查/.test(req)) return 'degraded';
    if (/依赖|镜像|环境|安装失败|构建失败/.test(req)) return 'infra';
    if (/修复|缺陷|bug|报错|异常|异常处理/i.test(req)) return 'bugfix';
    if (/测试|test|用例|覆盖率/i.test(req)) return 'tests';
    return 'bugfix';
  }

  /**
   * 模拟 SSE 任务事件流。
   * TODO: replace with EventSource('/api/tasks/{task_id}/events')
   *       或 POST /api/tasks 返回 task_id，再通过 SSE 订阅 StageEvent 流：
   *       { task_id, stage, status, message, ts }
   *       以及 TaskCard / ContextPack / PatchResult / VerifyResult / ReviewReport 事件。
   */
  async function runTaskStream(options) {
    var scenario = options.scenario;
    var token = options.token;
    var onEvent = options.onEvent;
    var events = scenario.events || [];

    for (var i = 0; i < events.length; i += 1) {
      if (token.cancelled) return { cancelled: true };
      await delay(events[i].delay == null ? 600 : events[i].delay);
      if (token.cancelled) return { cancelled: true };
      onEvent(events[i]);
    }
    return { cancelled: false };
  }

  return {
    delay: delay,
    validateRepo: validateRepo,
    shortRepo: shortRepo,
    pickScenario: pickScenario,
    runTaskStream: runTaskStream
  };
})();
