/* ==========================================================================
   api.js — the only link between the frontend and the meal_planner engine
   --------------------------------------------------------------------------
   How you open the page decides which path is used:
     * `python serve_web.py`, then http://127.0.0.1:8765/  -> real engine
     * double-click index.html (file://)                  -> local mock (offline demo)
   app.js only asks MPApi.state.live and no longer cares where the data comes from.
   ========================================================================== */
(function (global) {
  "use strict";

  // Leave empty when the frontend is served from the same origin; set the backend address here if the frontend runs on a different port or protocol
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

  /* Health check: if it fails, we're not behind serve_web.py, so quietly fall back to the mock */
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
