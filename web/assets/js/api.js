/* ==========================================================================
   api.js — 前端与 meal_planner 引擎之间的唯一连接点
   --------------------------------------------------------------------------
   打开方式决定走哪条路：
     * 用 `python serve_web.py` 打开 http://127.0.0.1:8765/  -> 真实引擎
     * 直接双击 index.html（file://）                          -> 本地 mock（离线演示）
   app.js 只问 MPApi.state.live，不再关心数据从哪来。
   ========================================================================== */
(function (global) {
  "use strict";

  // 同源部署时留空；如果前端单独起在别的端口/打开方式，可在这里写死后端地址
  var BASE = "";

  var state = {
    live: false,
    backend: "",
    model: "",
    tools: "local",
    hasKey: false,
    error: ""
  };

  function request(path, opts) {
    opts = opts || {};
    opts.cache = "no-store";
    return fetch(BASE + path, opts).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status + " " + path);
      return r.json();
    });
  }

  /* 探活：拿不到就说明没在 serve_web.py 后面跑，静默退回 mock */
  function detect() {
    return request("/api/health").then(function (h) {
      if (!h || !h.ok) return false;
      state.live = true;
      state.backend = h.backend || "auto";
      state.model = h.model || "";
      state.tools = h.tools || "local";
      state.hasKey = !!h.has_key;
      return true;
    }).catch(function (err) {
      state.error = String(err && err.message || err);
      return false;
    });
  }

  function bootstrap() { return request("/api/bootstrap"); }

  function run(text, answers) {
    return request("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: text, answers: answers || null })
    });
  }

  function reset() {
    return request("/api/reset", { method: "POST" }).catch(function () { return { ok: false }; });
  }

  global.MPApi = {
    state: state,
    detect: detect,
    bootstrap: bootstrap,
    run: run,
    reset: reset
  };
})(window);
