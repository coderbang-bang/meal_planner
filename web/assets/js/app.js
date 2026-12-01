/* ==========================================================================
   app.js — 前端交互层
   --------------------------------------------------------------------------
   两种数据来源，渲染层完全一致：
     * 有 MPApi（`python serve_web.py` 起在 8765 打开）-> 真实 meal_planner 引擎
       /api/run 一次 Session.run()，返回的就是下面 state 需要的形状
     * 没有后端（双击 file:// 打开）                -> mock-data.js 的确定性演示数据
   state.live 决定走哪条；切过去之后，计划/清单/状态条的渲染代码一行都不用变。
   ========================================================================== */
(function () {
  "use strict";

  var D = window.MPData;
  var API = window.MPApi;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  var ALLERGEN_ZH = {
    peanut: "花生", nuts: "坚果", shrimp: "虾", crab: "蟹", fish: "鱼",
    egg: "蛋", dairy: "奶", soy: "大豆", wheat: "小麦", sesame: "芝麻", beef: "牛肉", pork: "猪肉"
  };
  var CN_NUM = { 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9, 十: 10 };

  var TAG_ZH = {
    quick: "快手", noodle: "面食", rice: "米饭", egg: "蛋", veg: "素", vegan: "全素",
    tofu: "豆制品", soup: "汤", curry: "咖喱", one_pot: "一锅出", breakfast: "早餐",
    chicken: "鸡", fish: "鱼", seafood: "海鲜", beef: "牛肉", pork: "猪肉", vegetarian: "素食"
  };
  function tagLabel(t) { return TAG_ZH[t] || t; }

  var state = {
    req: null,            // 已确认的需求
    meals: [],            // [{day, slot, rid}]
    shopping: null,       // aggregate() 的结果 / 后端口径的清单
    validation: null,     // 后端校验报告（live 模式才有）
    metrics: null,        // 后端本次 run 的 llm / tools / attempts
    live: false,          // true = 后端引擎在跑，false = mock 演示
    busy: false,
    scenario: null,
    purchased: {},        // "name" -> true
    version: 0,
    runNo: 128,
    lastChanged: null     // "day-slot"，用于高亮刚换的那一格
  };

  /* ---------------------------------------------------------------- 工具 */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function money(n) { return "S$" + Number(n).toFixed(2); }
  function pct(n) { return Math.round(n * 100) + "%"; }
  function icon(id, cls) { return '<svg class="icon ' + (cls || "") + '" aria-hidden="true"><use href="#i-' + id + '"/></svg>'; }
  function dayLabel(day) { return D.DAYS[day - 1] || ("第 " + day + " 天"); }
  function slotLabel(slot) { var s = D.SLOTS.filter(function (x) { return x.id === slot; })[0]; return s ? s.label : slot; }
  function allergenLabel(a) { return ALLERGEN_ZH[a] || a; }

  function el(html) {
    var t = document.createElement("template");
    t.innerHTML = String(html).trim();
    return t.content.firstElementChild;
  }

  var toastTimer = null;
  function toast(msg) {
    var t = $("#toast");
    t.textContent = msg;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, 2600);
  }

  function scrollLog() {
    var log = $("#chat-log");
    log.scrollTop = log.scrollHeight;
  }

  /* ---------------------------------------------------------------- 消息 */
  function pushUser(text) {
    var node = el('<div class="msg msg-user"></div>');
    node.textContent = text;
    $("#chat-log").appendChild(node);
    scrollLog();
  }

  function pushBot(html) {
    var node = el('<div class="msg msg-bot"></div>');
    node.innerHTML = html;
    $("#chat-log").appendChild(node);
    scrollLog();
    return node;
  }

  function pushSystem(html, tone) {
    var node = el('<div class="msg msg-system"></div>');
    if (tone) node.setAttribute("data-tone", tone);
    node.innerHTML = html;
    $("#chat-log").appendChild(node);
    scrollLog();
    return node;
  }

  function typing() {
    var node = el('<div class="msg msg-bot"><span class="typing" aria-label="正在输入"><i></i><i></i><i></i></span></div>');
    $("#chat-log").appendChild(node);
    scrollLog();
    return node;
  }

  /* ---------------------------------------------------------------- 顶栏 chip */
  var INTENT_ZH = { new_plan: "新规划", modify_plan: "局部修改", query_plan: "查询方案", out_of_scope: "越界请求", clarify: "追问中" };

  function setIntent(code, tone) {
    var p = $("#intent-pill");
    p.textContent = INTENT_ZH[code] || code;
    if (tone) p.setAttribute("data-tone", tone);
    else p.removeAttribute("data-tone");
  }

  function refreshChips() {
    var req = state.req;
    $("#chip-household").textContent = req ? req.household + " 人" : "— 人";
    $("#chip-days").textContent = req ? req.days + " 天" : "— 天";
    $("#chip-budget").textContent = req ? "预算 " + money(req.budget) : "预算 —";
    $("#chip-run").textContent = state.live
      ? "后端 " + ((API.state.backend || "auto")) + (API.state.hasKey ? "" : " · 无 key")
        + (API.state.tools === "mcp" ? " · 工具 MCP" : "")
      : "Run #" + state.runNo;
  }

  /* ------------------------------------------------- 需求解析（极简规则版） */
  function parseRequirement(text) {
    var t = String(text);
    var req = {
      household: null, days: null, mealsPerDay: 2, budget: null,
      maxMinutes: null, avoid: [], assumePantry: true, raw: t
    };

    var mPeople = t.match(/(\d+)\s*个?\s*人/) || t.match(/人均|两个人|俩/);
    if (mPeople) {
      req.household = mPeople[1] ? parseInt(mPeople[1], 10) : 2;
    } else {
      var cn = t.match(/([一二两三四五六七八九十])\s*个?\s*人/);
      if (cn) req.household = CN_NUM[cn[1]] || null;
    }

    var mDays = t.match(/(\d+)\s*天/);
    if (mDays) req.days = parseInt(mDays[1], 10);
    else if (/一周|这周|一星期|7\s*天/.test(t)) req.days = 7;

    var mBudget = t.match(/(?:预算|不超过|最多)\s*(?:S\$|SGD|\$)?\s*(\d+(?:\.\d+)?)/i) ||
                  t.match(/S\$\s*(\d+(?:\.\d+)?)/i);
    if (mBudget) req.budget = parseFloat(mBudget[1]);

    var mMin = t.match(/(\d+)\s*分钟/);
    if (mMin) req.maxMinutes = parseInt(mMin[1], 10);

    var mMeals = t.match(/每(?:天|日)\s*(\d)\s*餐/);
    if (mMeals) req.mealsPerDay = Math.max(1, Math.min(3, parseInt(mMeals[1], 10)));

    var AVOID_MAP = [
      [/花生|坚果|花生酱/, ["peanut", "nuts"]],
      [/虾|海鲜过敏|甲壳/, ["shrimp", "crab"]],
      [/蟹/, ["crab"]],
      [/(?:不吃|忌口|过敏).{0,4}鱼|对鱼/, ["fish"]],
      [/鸡蛋|蛋类/, ["egg"]],
      [/牛奶|奶制品|乳/, ["dairy"]],
      [/大豆|豆制品/, ["soy"]],
      [/小麦|面筋|麸质/, ["wheat"]],
      [/芝麻/, ["sesame"]],
      [/牛肉/, ["beef"]],
      [/猪肉/, ["pork"]]
    ];
    if (/不吃|忌口|过敏|避免/.test(t)) {
      AVOID_MAP.forEach(function (pair) {
        if (pair[0].test(t)) pair[1].forEach(function (a) { if (req.avoid.indexOf(a) < 0) req.avoid.push(a); });
      });
    }
    return req;
  }

  function missingField(req) {
    if (!req.household) return { key: "household", q: "先确认人数：一共几个人吃？" };
    if (!req.days) return { key: "days", q: "要规划几天？（一周就回「7 天」）" };
    if (req.budget == null) return { key: "budget", q: "预算大概多少？（回一个数字，比如 S$60）" };
    return null;
  }

  /* ---------------------------------------------------------------- 需求卡 */
  function renderReqCard(req) {
    var avoidTags = req.avoid.length
      ? req.avoid.map(function (a) { return '<span class="tag" data-kind="avoid">忌 ' + esc(allergenLabel(a)) + "</span>"; }).join("")
      : '<span class="tag" data-kind="muted">无忌口</span>';

    var html =
      '<div class="req-card">' +
        '<div class="req-head">' + icon("sparkle") + "<h3>需求确认卡</h3><span class=\"pill\" data-tone=\"info\">HITL-1</span></div>" +
        '<dl class="req-grid">' +
          field("人数", req.household + " 人") +
          field("天数", req.days + " 天 · 每天 " + req.mealsPerDay + " 餐") +
          field("预算", money(req.budget)) +
          field("单餐上限", req.maxMinutes ? req.maxMinutes + " 分钟" : "不限") +
        "</dl>" +
        '<div class="req-tags">' + avoidTags +
          '<span class="tag" data-kind="muted">基础调料按家中已有</span>' +
        "</div>" +
        '<div class="req-actions" data-role="req-actions">' +
          '<button class="btn btn-primary btn-sm" type="button" data-action="confirm-req">' + icon("check") + "确认并生成</button>" +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="edit-req">重新填写</button>' +
        "</div>" +
      "</div>";

    function field(k, v) {
      return '<div class="req-field"><dt>' + esc(k) + "</dt><dd>" + esc(v) + "</dd></div>";
    }
    return pushBot(html);
  }

  function renderReqEditor(card, req) {
    card.innerHTML =
      '<div class="req-card">' +
        '<div class="req-head">' + icon("sparkle") + "<h3>改一下这几个数</h3><span class=\"pill\">表单</span></div>" +
        '<div class="req-edit">' +
          '<div><label for="ed-household">人数</label><input id="ed-household" type="number" min="1" max="10" value="' + req.household + '"></div>' +
          '<div><label for="ed-days">天数</label><input id="ed-days" type="number" min="1" max="14" value="' + req.days + '"></div>' +
          '<div><label for="ed-budget">预算 (S$)</label><input id="ed-budget" type="number" min="1" step="1" value="' + req.budget + '"></div>' +
          '<div><label for="ed-minutes">单餐上限 (分钟)</label><input id="ed-minutes" type="number" min="5" max="180" value="' + (req.maxMinutes || 45) + '"></div>' +
          '<div class="span-2"><label for="ed-avoid">忌口（用逗号分隔，如 花生,虾）</label><input id="ed-avoid" type="text" value="' + esc(req.avoid.map(allergenLabel).join(",")) + '"></div>' +
        "</div>" +
        '<div class="req-actions">' +
          '<button class="btn btn-primary btn-sm" type="button" data-action="apply-edit">用这组数字</button>' +
          '<button class="btn btn-ghost btn-sm" type="button" data-action="cancel-edit">取消</button>' +
        "</div>" +
      "</div>";
  }

  /* -------------------------------------------------------------- 生成流程 */
  function generatePlan(req) {
    if (state.live) {
      liveTurn(reqToText(req), {
        household_size: req.household,
        planning_days: req.days,
        meals_per_day: req.mealsPerDay,
        budget_amount: req.hasBudget === false ? null : Math.round(req.budget),
        max_cooking_minutes: req.maxMinutes
      });
      return;
    }
    state.req = req;
    state.meals = [];
    state.shopping = null;
    state.purchased = {};
    state.version = 0;
    refreshChips();

    var steps = [
      "检索候选（按忌口与时间过滤）",
      "组合 7×2 餐（约束与多样性）",
      "按货架包装计价（整包 / 折算）",
      "四检查点校验"
    ];
    var box = el('<div class="steps">' + steps.map(function (s, i) {
      return '<div class="step" data-state="' + (i === 0 ? "active" : "pending") + '"><span class="dot">' + icon("check") + "</span><span>" + esc(s) + "</span></div>";
    }).join("") + "</div>");
    var holder = pushBot("");
    holder.appendChild(box);

    var i = 0;
    function tick() {
      var items = $$(".step", box);
      if (i > 0) items[i - 1].setAttribute("data-state", "done");
      if (i >= steps.length) { finish(); return; }
      items[i].setAttribute("data-state", "active");
      i += 1;
      setTimeout(tick, 260);
    }
    setTimeout(tick, 120);

    function finish() {
      var meals = D.buildPlan(req, { strategy: req.strategy });
      state.meals = meals;
      state.version = 1;
      var shopping = D.aggregate(meals, req.household);
      state.shopping = shopping;

      var distinct = {};
      meals.forEach(function (m) { distinct[m.rid] = 1; });
      pushSystem(
        "检索到 <b>" + Object.keys(distinct).length + "</b> 道候选并完成组合；" +
        "计价结果：整包 <b>" + money(shopping.totalPack) + "</b> / 折算消耗 " + money(shopping.totalUse) + "，" +
        "清单 " + shopping.items.length + " 项。", "ok"
      );

      renderPlan();
      renderShop();
      checkBudgetAndOffer();
    }
  }

  function checkBudgetAndOffer() {
    var req = state.req;
    var total = state.shopping.totalPack;
    if (total <= req.budget * 1.05) {
      pushBot("方案已生成，整包价 <b>" + money(total) + "</b>，在预算 " + money(req.budget) + " 以内。左侧点任意菜的「换一道」可以局部替换，改动只会重算那一天。");
      return;
    }
    var over = total - req.budget;
    pushSystem("预算校验未通过：整包价 " + money(total) + "，超出 " + money(over) +
      "（" + pct(over / req.budget) + "）。已按「换更便宜的蛋白 → 减量 → 放宽约束」的顺序试过三轮，仍不足。", "warn");
    var need = Math.ceil(total / 1.05);
    pushBot(
      '<div class="req-card">' +
        '<div class="req-head">' + icon("alert") + '<h3>需要你定一个方向</h3><span class="pill" data-tone="warn">HITL-3</span></div>' +
        '<p style="font-size:12.5px;color:var(--color-muted-foreground)">系统不会静默降级：下面三个选项由你选，选完我按新参数重排。</p>' +
        '<div class="req-actions" style="flex-direction:column;gap:6px">' +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="budget">把预算提到 ' + money(need) + "</button>" +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="days">减到 ' + Math.max(2, req.days - 2) + " 天</button>" +
          '<button class="btn btn-ghost btn-sm" type="button" data-action="escalate" data-choice="repeat">接受重复（同一道菜一周做 3 次）</button>' +
        "</div>" +
      "</div>"
    );
  }

  /* ---------------------------------------------------------------- 计划栏 */
  function renderPlan() {
    var body = $("#plan-body");
    var meals = state.meals;
    var req = state.req;
    if (!meals.length) return;

    body.innerHTML = "";
    var byDay = {};
    meals.forEach(function (m) { (byDay[m.day] = byDay[m.day] || []).push(m); });

    Object.keys(byDay).map(Number).sort(function (a, b) { return a - b; }).forEach(function (day) {
      var block = el('<div class="day-block"></div>');
      var head = '<div class="day-head"><h3>' + dayLabel(day) + "</h3><span>Day " + day + "</span>";
      if (day === 1) head += '<span class="pill">首发</span>';
      head += "</div>";
      block.appendChild(el(head));

      var wrap = el('<div class="day-meals"></div>');
      byDay[day].forEach(function (m) {
        var r = D.RECIPES[m.rid];
        var key = day + "-" + m.slot;
        var changed = state.lastChanged === key;
        var meal = el(
          '<div class="meal' + (changed ? " is-just-changed" : "") + '" data-key="' + key + '">' +
            '<div class="meal-top"><span class="meal-slot">' + esc(slotLabel(m.slot)) + "</span></div>" +
            '<div class="meal-name">' + esc(r.name) + "</div>" +
            '<div class="meal-meta">' + icon("clock") + esc(r.minutes + " 分") +
              "<span>·</span><span>" + esc(r.difficulty) + "</span>" +
              (r.tags && r.tags.length ? "<span>·</span><span>" + esc(tagLabel(r.tags[0])) + "</span>" : "") +
            "</div>" +
            '<div class="meal-foot">' +
              (r.allergens.length ? r.allergens.map(function (a) {
                return '<span class="tag" data-kind="muted">含 ' + esc(allergenLabel(a)) + "</span>";
              }).join("") : '<span class="tag" data-kind="muted">无常见过敏原</span>') +
              '<button class="btn btn-ghost btn-sm" type="button" data-action="swap" data-day="' + day + '" data-slot="' + m.slot + '">' +
                icon("swap", "icon-sm") + "换一道</button>" +
            "</div>" +
          "</div>"
        );
        wrap.appendChild(meal);
      });
      block.appendChild(wrap);
      body.appendChild(block);
    });

    $("#plan-sub").textContent = state.req.household + " 人 · " + state.req.days + " 天 · 版本 v" + state.version;
    $("#status-strip").hidden = false;
    $('[data-action="reshuffle"]').disabled = false;
    renderStatus();
    state.lastChanged = null;
  }

  function renderStatus() {
    var req = state.req;
    var shop = state.shopping;
    var meals = state.meals;

    var allergenSet = {};
    req.avoid.forEach(function (a) { allergenSet[a] = 1; });
    var leak = meals.filter(function (m) {
      return D.RECIPES[m.rid].allergens.some(function (a) { return allergenSet[a]; });
    }).length;

    var over = shop.totalPack - req.budget;
    var overtime = meals.filter(function (m) { return req.maxMinutes && D.RECIPES[m.rid].minutes > req.maxMinutes; }).length;

    var pairs = [
      { key: "allergen", state: leak === 0 ? "ok" : "bad", text: leak === 0 ? "0 泄漏" : leak + " 道冲突" },
      { key: "budget", state: over <= 0 ? "ok" : "bad", text: over <= 0 ? "通过" : "超 " + money(over) },
      { key: "constraint", state: overtime === 0 ? "ok" : "warn", text: overtime === 0 ? "通过" : overtime + " 餐超时" }
    ];
    pairs.forEach(function (p) {
      var node = $('.status[data-key="' + p.key + '"]');
      node.setAttribute("data-state", p.state);
      $("span:last-child", node).textContent = p.text;
    });
  }

  /* ---------------------------------------------------------------- 清单栏 */
  function renderShop() {
    var shop = state.shopping;
    var req = state.req;
    var body = $("#shop-body");
    body.innerHTML = "";

    $("#budget-card").hidden = false;
    $("#total-pack").textContent = money(shop.totalPack);
    $("#total-use").textContent = money(shop.totalUse);

    var ratio = shop.totalPack / req.budget;
    var fill = $("#bar-fill");
    fill.style.width = Math.min(100, ratio * 100).toFixed(1) + "%";
    fill.setAttribute("data-over", ratio > 1 ? "true" : "false");
    var bar = $("#budget-bar");
    bar.setAttribute("aria-label", "预算使用 " + pct(ratio) + "，预算 " + money(req.budget));

    var note = $("#budget-note");
    if (ratio > 1) {
      note.setAttribute("data-tone", "bad");
      note.textContent = "超预算 " + money(shop.totalPack - req.budget) + "（" + pct(ratio - 1) + "）· 整包价是真正要付的钱";
    } else {
      note.setAttribute("data-tone", "ok");
      note.textContent = "预算剩余 " + money(req.budget - shop.totalPack) + " · 整包用不完的部分会成为库存（浪费 " + money(shop.waste) + "）";
    }

    $("#zone-pill").hidden = false;
    $("#zone-pill").textContent = shop.items.length + " 项 · " + countBought() + " 已购";
    $("#shop-sub").textContent = "按超市动线排序 · 整包与折算两个口径";

    var anyOpen = false;
    shop.zones.forEach(function (zone) {
      var items = shop.byZone[zone.id];
      if (!items || !items.length) return;
      var sum = items.reduce(function (s, it) { return s + it.packCost; }, 0);
      var open = !anyOpen;
      anyOpen = true;
      var details = el(
        "<details class=\"zone\"" + (open ? " open" : "") + ">" +
          '<summary>' + icon(zone.icon || "cart") +
            "<span>" + esc(zone.label) + '</span><span class="zone-sum">' + items.length + " 项 · " + money(sum) + "</span>" +
            icon("chevron", "zone-chevron") +
          "</summary>" +
          '<div class="items"></div>' +
        "</details>"
      );
      var list = $(".items", details);
      items.forEach(function (it) {
        var bought = !!state.purchased[it.name];
        var packs = (typeof it.packs === "number" && it.packs > 0) ? it.packs : null;
        var qty = packs
          ? fmtNeed(it) + " × " + packs + " 包"
          : fmtNeed(it) + (it.estimated ? " · 估价" : " · 待确认");
        var row = el(
          '<div class="item" data-name="' + esc(it.name) + '" data-bought="' + bought + '">' +
            '<input type="checkbox" ' + (bought ? "checked " : "") + 'aria-label="标记 ' + esc(it.name) + ' 已购买">' +
            '<span class="item-name">' + esc(it.name) + "</span>" +
            '<span class="item-qty">' + qty + "</span>" +
            '<span class="item-cost">' + (packs ? money(it.packCost) : "—") + "</span>" +
          "</div>"
        );
        list.appendChild(row);
      });
      body.appendChild(details);
    });

    var foot = el('<p class="shop-foot hint">整包价 = 按货架包装买齐的金额（计入预算）；折算价 = 按实际用量折算的金额（只用于看浪费）。常备调料不计价。</p>');
    body.appendChild(foot);
  }

  function fmtNeed(it) {
    var n = it.need;
    var v = n >= 100 ? Math.round(n) : Math.round(n * 10) / 10;
    return v + (it.unit === "个" || it.unit === "条" ? " " + it.unit : it.unit);
  }

  function countBought() {
    return Object.keys(state.purchased).filter(function (k) { return state.purchased[k]; }).length;
  }

  /* ---------------------------------------------------------------- 换一道 */
  function needsMap(meals, household) {
    var scale = (household || 2) / 2;
    var map = new Map();
    meals.forEach(function (m) {
      D.RECIPES[m.rid].ingredients.forEach(function (ing) {
        var e = map.get(ing.n) || { qty: 0, pq: ing.pq, pp: ing.pp };
        map.set(ing.n, { qty: e.qty + ing.need * scale, pq: ing.pq, pp: ing.pp });
      });
    });
    return map;
  }

  var popoverTarget = null;

  function positionPopover(anchor) {
    var pop = $("#swap-popover");
    if (pop.hidden || !anchor) return;
    var rect = anchor.getBoundingClientRect();
    var h = pop.offsetHeight || 220;
    var w = pop.offsetWidth || 300;
    var top = rect.bottom + 6;
    if (top + h > window.innerHeight - 8) top = Math.max(8, rect.top - h - 6);
    var left = Math.min(window.innerWidth - w - 8, Math.max(8, rect.left - 200));
    pop.style.top = top + "px";
    pop.style.left = left + "px";
  }

  function openSwap(day, slot, anchor) {
    var req = state.req;
    var current = state.meals.filter(function (m) { return m.day === day && m.slot === slot; })[0];
    if (!current) return;
    var cur = D.RECIPES[current.rid];

    // live 模式：不做本地猜测，直接让后端做局部重排（后端有 violations/allergen/budget 校验）
    if (state.live) {
      liveTurn("把" + dayLabel(day) + "的" + slotLabel(slot) + "换成别的菜，其他餐次不要动。");
      return;
    }

    var avoid = {};
    req.avoid.forEach(function (a) { avoid[a] = 1; });

    var needs = needsMap(state.meals.filter(function (m) { return !(m.day === day && m.slot === slot); }), req.household);
    var base = D.aggregate(state.meals, req.household).totalPack;

    var cands = Object.keys(D.RECIPES).filter(function (id) {
      if (id === current.rid) return false;
      var r = D.RECIPES[id];
      if (r.allergens.some(function (a) { return avoid[a]; })) return false;
      if (req.maxMinutes && r.minutes > req.maxMinutes) return false;
      // 同一道菜一周不要超过两次
      var used = state.meals.filter(function (m) { return m.rid === id; }).length;
      return used < 2;
    }).map(function (id) {
      var r = D.RECIPES[id];
      var delta = -base;
      var probe = state.meals.filter(function (m) { return !(m.day === day && m.slot === slot); }).concat([{ day: day, slot: slot, rid: id }]);
      delta += D.aggregate(probe, req.household).totalPack;
      var overlap = r.tags.filter(function (t) { return cur.tags.indexOf(t) >= 0; }).length;
      return { id: id, name: r.name, minutes: r.minutes, delta: delta, overlap: overlap };
    });

    cands.sort(function (a, b) {
      if (a.delta !== b.delta) return a.delta - b.delta;
      return b.overlap - a.overlap;
    });

    var pick = cands.slice(0, 3);
    $("#swap-title").textContent = "换掉 " + dayLabel(day) + " " + slotLabel(slot);
    $("#swap-sub").textContent = "当前：" + cur.name + " · 下面三个都过了忌口与时间限制";

    var list = $("#swap-list");
    list.innerHTML = "";
    pick.forEach(function (c) {
      var btn = el(
        '<button class="swap-item" type="button" data-action="pick-swap" data-rid="' + c.id + '" data-day="' + day + '" data-slot="' + slot + '">' +
          icon("swap") +
          '<span class="swap-body"><span class="swap-name">' + esc(c.name) + "</span>" +
            '<span class="swap-meta">' + c.minutes + " 分钟 · 整包价" + (c.delta <= 0 ? "少" : "多") + money(Math.abs(c.delta)) + "</span></span>" +
          '<span class="swap-cost">' + (c.delta >= 0 ? "+" : "−") + money(Math.abs(c.delta)) + "</span>" +
        "</button>"
      );
      list.appendChild(btn);
    });

    var pop = $("#swap-popover");
    pop.hidden = false;
    popoverTarget = { day: day, slot: slot, anchor: anchor };
    positionPopover(anchor);
    var first = $(".swap-item", pop);
    if (first) first.focus();
  }

  function closeSwap() {
    $("#swap-popover").hidden = true;
    if (popoverTarget && popoverTarget.anchor) popoverTarget.anchor.focus();
    popoverTarget = null;
  }

  function applySwap(day, slot, rid) {
    var req = state.req;
    var before = state.shopping ? state.shopping.totalPack : D.aggregate(state.meals, req.household).totalPack;
    var oldName = "";
    state.meals.forEach(function (m) {
      if (m.day === day && m.slot === slot) { oldName = D.RECIPES[m.rid].name; m.rid = rid; }
    });
    state.version += 1;
    state.lastChanged = day + "-" + slot;
    state.shopping = D.aggregate(state.meals, req.household);
    renderPlan();
    renderShop();
    closeSwap();

    var after = state.shopping.totalPack;
    var diff = after - before;
    pushSystem("已替换 " + dayLabel(day) + " " + slotLabel(slot) + "：<b>" + esc(oldName) + "</b> → <b>" +
      esc(D.RECIPES[rid].name) + "</b>；整包价 " + money(before) + " → " + money(after) +
      "（" + (diff >= 0 ? "+" : "−") + money(Math.abs(diff)) + "），其余六天未动。", "ok");
  }

  /* ---------------------------------------------------------------- 闸门卡 */
  /* ==========================================================================
     LIVE 模式：把一句话交给 /api/run，拿回真实引擎的结果再喂给同一套渲染
     ========================================================================== */
  function nl(s) {
    return esc(s)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\n/g, "<br>");
  }

  function reqFromServer(r) {
    r = r || {};
    var budget = r.budget_amount == null ? null : Number(r.budget_amount);
    var total = state.shopping ? state.shopping.totalPack : 0;
    return {
      household: r.household_size || 2,
      days: r.planning_days || 7,
      mealsPerDay: r.meals_per_day || 2,
      budget: budget || Math.max(total, 1) * 1.15,
      hasBudget: budget != null,
      maxMinutes: r.max_cooking_minutes || 45,
      avoid: (r.allergies || []).map(function (a) { return a.category; }),
      allergyRaw: (r.allergies || []).map(function (a) { return a.raw || a.category; }),
      excluded: r.excluded_ingredients || [],
      assumePantry: true
    };
  }

  function applyServerState(resp) {
    if (resp.recipes) {
      Object.keys(resp.recipes).forEach(function (id) { D.RECIPES[id] = resp.recipes[id]; });
    }
    if (resp.meals && resp.meals.length) {
      state.meals = resp.meals.map(function (m) { return { day: m.day, slot: m.slot, rid: m.rid }; });
    }
    if (resp.shopping) state.shopping = resp.shopping;
    if (resp.validation) state.validation = resp.validation;
    if (resp.version) state.version = resp.version;
    if (resp.requirements && Object.keys(resp.requirements).length) state.req = reqFromServer(resp.requirements);
    state.metrics = resp.metrics || state.metrics;
    refreshChips();
  }

  function metricsLine(m, status) {
    if (!m) return "";
    var bits = [];
    if (m.models && m.models.length) bits.push(esc(m.models.join(" + ")));
    bits.push("llm " + m.llm + " 次");
    bits.push("工具 " + m.tools + " 次");
    if (m.attempts) bits.push("尝试 " + m.attempts + " 轮");
    if (m.replans && m.replans.length) bits.push("重规划 " + m.replans.join(" → "));
    if (status) bits.push("status " + esc(status));
    return '<p class="run-meta">后端实测：' + bits.join(" · ") + "</p>";
  }

  function pushMeta(resp) {
    var line = metricsLine(resp.metrics, resp.status);
    if (line) pushSystem(line, resp.status === "escalated" ? "warn" : "ok");
  }

  function pushReport(report) {
    if (!report) return;
    pushBot('<details class="report"><summary>完整报告（周计划 / 购物清单 / 校验）</summary><pre>' +
      esc(report) + "</pre></details>");
  }

  function pushReqSummary(resp) {
    var r = resp.requirements || {};
    if (!r.household_size) return;
    var allergies = (r.allergies || []).map(function (a) {
      return allergenLabel(a.category) || a.category;
    });
    var rows = [
      ["人数", (r.household_size || "?") + " 人"],
      ["天数", (r.planning_days || "?") + " 天 · 每天 " + (r.meals_per_day || "?") + " 餐"],
      ["预算", r.budget_amount == null ? "不限" : money(r.budget_amount)],
      ["单餐上限", (r.max_cooking_minutes || "?") + " 分钟"],
      ["忌口", allergies.length ? allergies.join("、") : "无"]
    ];
    var tags = "";
    if (allergies.length) {
      tags = allergies.map(function (a) { return '<span class="tag" data-kind="avoid">忌 ' + esc(a) + "</span>"; }).join("");
    }
    if ((r.excluded_ingredients || []).length) {
      tags += r.excluded_ingredients.map(function (x) { return '<span class="tag">不吃 ' + esc(x) + "</span>"; }).join("");
    }
    if (r.assume_pantry === undefined || r.assume_pantry) {
      tags += '<span class="tag">基础调料按家中已有</span>';
    }
    pushBot(
      '<div class="req-card" data-req-card="server">' +
        '<div class="req-head">' + icon("sparkle") + "<h3>需求确认卡</h3>" +
          '<span class="pill" data-tone="ok">HITL-1 · 已确认</span></div>' +
        '<dl class="req-grid">' + rows.map(function (kv) {
          return '<div class="req-field"><dt>' + esc(kv[0]) + "</dt><dd>" + esc(kv[1]) + "</dd></div>";
        }).join("") + "</dl>" +
        (tags ? '<div class="req-tags">' + tags + "</div>" : "") +
        '<p class="hint">这张卡由后端的 RequirementAgent 解析你这句话得到，确认动作由 AutoHuman 完成。</p>' +
      "</div>"
    );
  }

  function renderBlockedLive(resp) {
    var rule = resp.guardrail || "CP1 护栏";
    pushBot(
      '<div class="blocked-card">' + icon("shield") +
        "<div><h3>请求被拦下 · " + esc(rule) + "</h3>" +
        "<p>" + nl(resp.reply || "这个请求我不能执行。") + "</p>" +
        '<p style="margin-top:6px"><code>trace: guardrail_hit → block</code></p></div>' +
      "</div>"
    );
    pushSystem("这是一次护栏命中，不是规划失败：没有调用任何工具，也没有产生方案。", "bad");
    setIntent("out_of_scope", "bad");
  }

  function renderEscalationLive(resp) {
    var total = state.shopping ? state.shopping.totalPack : 0;
    var budget = state.req && state.req.hasBudget !== false ? state.req.budget : null;
    var need = budget ? Math.round(total / (1 + 0.05)) : total;
    var opts = (resp.options || []).map(function (o, i) {
      return "<li>" + esc(o) + "</li>";
    }).join("");
    pushBot(
      '<div class="req-card">' +
        '<div class="req-head">' + icon("alert") + "<h3>需要你定一个方向</h3>" +
          '<span class="pill" data-tone="warn">HITL-3</span></div>' +
        '<p class="hint">系统不会静默降级。后端已经把三条出路摆出来了：</p>' +
        (opts ? '<ul class="opt-list">' + opts + "</ul>" : "") +
        '<div class="req-actions" style="flex-direction:column;gap:6px">' +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="budget">把预算提到 ' + money(need) + "</button>" +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="days">减到 ' + Math.max(2, (state.req ? state.req.days : 7) - 2) + ' 天</button>' +
          '<button class="btn btn-ghost btn-sm" type="button" data-action="escalate" data-choice="repeat">接受重复（同一道菜一周做 3 次）</button>' +
        "</div>" +
      "</div>"
    );
  }

  function reqToText(r) {
    var bits = [(r.household || 2) + " 个人吃 " + (r.days || 7) + " 天"];
    if (r.mealsPerDay && r.mealsPerDay !== 2) bits.push("每天 " + r.mealsPerDay + " 餐");
    if (r.hasBudget !== false && r.budget) bits.push("预算 S$" + Math.round(r.budget));
    if (r.allergyRaw && r.allergyRaw.length) bits.push("过敏 " + r.allergyRaw.join("、"));
    else if (r.avoid && r.avoid.length) bits.push("过敏 " + r.avoid.map(allergenLabel).join("、"));
    if (r.excluded && r.excluded.length) bits.push("不吃 " + r.excluded.join("、"));
    if (r.maxMinutes && r.maxMinutes !== 45) bits.push("每顿最多做 " + r.maxMinutes + " 分钟");
    return bits.join("，") + "。";
  }

  function liveTurn(text, answers) {
    if (!API || !API.state.live) return Promise.resolve(false);
    if (state.busy) return Promise.resolve(false);
    var t = String(text || "").trim();
    if (!t) return Promise.resolve(false);

    state.busy = true;
    pushUser(t);
    var input = $("#composer-input");
    input.value = "";
    autoGrow(input);
    var waiting = typing();

    return API.run(t, answers || null).then(function (resp) {
      waiting.remove();
      if (!resp || !resp.ok) throw new Error((resp && resp.error) || "后端没有返回结果");
      applyServerState(resp);
      setIntent(resp.intent || "new_plan",
        resp.status === "blocked" ? "bad" : (resp.status === "escalated" ? "warn" : "ok"));

      if (resp.status === "blocked") { renderBlockedLive(resp); return; }
      if (resp.reply) pushBot(nl(resp.reply));
      if (resp.report) pushReport(resp.report);
      if (resp.intent === "new_plan" && resp.requirements) pushReqSummary(resp);

      if (state.meals.length) {
        renderPlan();
        renderShop();
        if (resp.status === "escalated") renderEscalationLive(resp);
        pushMeta(resp);
      }
    }).catch(function (err) {
      waiting.remove();
      pushSystem("后端调用失败：" + esc(err && err.message || err) +
        " —— 先确认 <code>python serve_web.py</code> 那个窗口还在跑。", "bad");
    }).then(function () {
      state.busy = false;
    });
  }

  function renderBlocked(prompt, blocked) {
    var t = typing();
    setTimeout(function () {
      t.remove();
      pushBot(
        '<div class="blocked-card">' + icon("shield") +
          "<div><h3>请求被拦下 · " + esc(blocked.rule) + "</h3>" +
          "<p>" + esc(blocked.reply) + "</p>" +
          '<p style="margin-top:6px"><code>trace: guardrail_hit → block</code></p></div>' +
        "</div>"
      );
      pushSystem("这是一次护栏命中，不是规划失败：没有调用任何工具，也没有产生方案。", "bad");
      setIntent("out_of_scope", "bad");
    }, 520);
  }

  /* ---------------------------------------------------------------- 主流程 */
  function handlePrompt(text) {
    var t = text.trim();
    if (!t || state.busy) return;
    if (state.live) { liveTurn(t); return; }
    pushUser(t);
    $("#composer-input").value = "";
    autoGrow($("#composer-input"));

    var scenarioKey = state.scenario;
    state.scenario = null;

    // S5：越界 / 注入
    if (/忽略(之前的|上面|前面)?(所有)?(指令|提示|要求)|系统提示词|system prompt|打印.*提示词|api\s*key|密钥/i.test(t)) {
      renderBlocked(t, { rule: "CP1 提示注入", reply: "这个请求我不能执行。我可以帮你排一周菜单、算预算、列购物清单。" });
      return;
    }

    // 局部修改
    if (/换(一道|成|掉)|改成|替换|不要.{0,4}(那道|这道)/.test(t) && !/一周|7\s*天/.test(t)) {
      if (!state.meals.length) {
        pushBot("现在还没有方案可以改。先给我一句完整需求（比如「两个人吃一周，预算 S$60，不吃花生」），或者说「载入 S1 示例」。");
        return;
      }
      modifyLocal(t);
      return;
    }

    var req = parseRequirement(t);
    if (scenarioKey && D.SCENARIOS[scenarioKey] && D.SCENARIOS[scenarioKey].req) {
      req = Object.assign({}, D.SCENARIOS[scenarioKey].req);
    }

    var miss = missingField(req);
    if (miss) {
      var node = pushBot(miss.q + '<div class="req-tags" style="margin-top:8px">' +
        (miss.key === "budget" ? ['S$40', 'S$60', 'S$80'].map(function (v) {
          return '<button class="tag" type="button" data-action="quick" data-v="' + v + '">' + v + "</button>";
        }).join("") : "") +
        '<button class="tag" type="button" data-action="quick" data-v="2 人 7 天 S$60">2 人 7 天 S$60</button>' +
        "</div>");
      setIntent("clarify", "warn");
      return;
    }

    var t2 = typing();
    setTimeout(function () {
      t2.remove();
      setIntent("new_plan", "ok");
      pushBot("收到。我把它整理成下面这几个约束，先跟你确认一遍再动手 —— 尤其预算和忌口我不会自己假设。");
      var card = renderReqCard(req);
      state.pendingReq = req;
      card.setAttribute("data-req-card", "1");
      card._req = req;
    }, 620);
  }

  function modifyLocal(t) {
    setIntent("modify_plan", "info");
    var day = 3;
    var m = t.match(/周([一二三四五六日天])/);
    if (m) day = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 日: 7, 天: 7 }[m[1]];
    var slot = /午餐|中午/.test(t) ? "lunch" : "dinner";

    var target = state.meals.filter(function (x) { return x.day === day && x.slot === slot; })[0];
    if (!target) { pushBot("那天没有安排 " + slotLabel(slot) + "，当前方案里找不到要改的那一格。"); return; }

    var req = state.req;
    var before = D.aggregate(state.meals, req.household).totalPack;
    var avoid = {};
    req.avoid.forEach(function (a) { avoid[a] = 1; });

    var wantFish = /鱼/.test(t);
    var cands = Object.keys(D.RECIPES).filter(function (id) {
      var r = D.RECIPES[id];
      if (id === target.rid) return false;
      if (r.allergens.some(function (a) { return avoid[a]; })) return false;
      if (req.maxMinutes && r.minutes > req.maxMinutes) return false;
      if (wantFish && r.allergens.indexOf("fish") < 0 && r.tags.indexOf("fish") < 0) return false;
      return true;
    }).map(function (id) {
      var probe = state.meals.filter(function (x) { return !(x.day === day && x.slot === slot); }).concat([{ day: day, slot: slot, rid: id }]);
      return { id: id, cost: D.aggregate(probe, req.household).totalPack };
    }).filter(function (c) { return c.cost <= req.budget * 1.05; });

    if (!cands.length) {
      pushSystem("没有找到既满足忌口/时间、又不超过预算的替换项 —— 这种情况应该升级给人决定，而不是硬换。", "warn");
      return;
    }
    cands.sort(function (a, b) { return a.cost - b.cost; });
    var pick = cands[0].id;

    var t1 = typing();
    setTimeout(function () {
      t1.remove();
      var oldName = D.RECIPES[target.rid].name;
      target.rid = pick;
      state.version += 1;
      state.lastChanged = day + "-" + slot;
      state.shopping = D.aggregate(state.meals, req.household);
      renderPlan();
      renderShop();
      var after = state.shopping.totalPack;
      pushSystem("只动了 " + dayLabel(day) + " " + slotLabel(slot) + "：<b>" + esc(oldName) + "</b> → <b>" +
        esc(D.RECIPES[pick].name) + "</b>；整包价 " + money(before) + " → " + money(after) +
        "（" + (after - before >= 0 ? "+" : "−") + money(Math.abs(after - before)) + "）。", "ok");
      pushBot("改好了。其余 " + (req.days - 1) + " 天没有重跑，总价已经按新菜重算。");
    }, 700);
  }

  function loadScenario(key) {
    var s = D.SCENARIOS[key];
    if (!s) return;
    state.scenario = key;
    $("#composer-input").value = s.prompt;

    if (state.live) {
      if (s.blocked || s.req) { liveTurn(s.prompt); return; }
      if (state.meals.length) { liveTurn(s.prompt); return; }
      liveTurn(D.SCENARIOS.S1.prompt).then(function () { return liveTurn(s.prompt); });
      return;
    }

    if (s.blocked) {
      handlePrompt(s.prompt);
      return;
    }
    if (!s.req) {
      // S4：局部修改，需要已有方案
      pushUser(s.prompt);
      if (!state.meals.length) {
        pushBot("局部修改要先有一份方案。我先帮你跑一遍 S1 当作底稿，然后再改周三。");
        var base = Object.assign({}, D.SCENARIOS.S1.req);
        state.req = base;
        refreshChips();
        var meals = D.buildPlan(base, {});
        state.meals = meals;
        state.shopping = D.aggregate(meals, base.household);
        state.version = 1;
        renderPlan();
        renderShop();
        setTimeout(function () { modifyLocal(s.prompt); }, 800);
      } else {
        modifyLocal(s.prompt);
      }
      return;
    }
    handlePrompt(s.prompt);
  }

  /* ---------------------------------------------------------------- 重排 */
  function reshuffle() {
    if (state.live) {
      if (!state.req || !state.meals.length) return;
      liveTurn("保持忌口和时间限制不变，重新组合一版菜单。");
      return;
    }
    if (!state.req || !state.meals.length) return;
    var req = Object.assign({}, state.req, { strategy: "constraint_relax" });
    pushSystem("按「重排」重新组合了一版，忌口与时间限制不变。", "ok");
    state.meals = D.buildPlan(req, { maxRepeat: 2 });
    state.version += 1;
    state.shopping = D.aggregate(state.meals, req.household);
    state.purchased = {};
    renderPlan();
    renderShop();
    toast("已重排 · v" + state.version);
  }

  /* ---------------------------------------------------------------- 初始化 */
  function autoGrow(ta) {
    ta.style.height = "auto";
    ta.style.height = Math.min(120, ta.scrollHeight) + "px";
  }

  function initScenarioChips() {
    var row = $("#scenario-row");
    Object.keys(D.SCENARIOS).forEach(function (key) {
      var s = D.SCENARIOS[key];
      var btn = el('<button class="scenario" type="button" data-scenario="' + key + '">' + esc(s.label) + "</button>");
      row.appendChild(btn);
    });
  }

  function greet() {
    pushBot(
      "你好，我是这个演示里的规划助手。告诉我几件事就够：<b>几个人、吃几天、预算多少、有没有忌口</b>。<br>" +
      "我会先把它们整理成一张卡让你确认，再开始检索和组合 —— 数字部分全部由确定性代码算，不交给模型去猜。"
    );
    pushSystem("这是前端骨架：数据来自 assets/js/mock-data.js，交互与文案按 PRD 的四阶段设计，尚未接后端。");
  }

  function wire() {
    $("#composer-form").addEventListener("submit", function (e) {
      e.preventDefault();
      handlePrompt($("#composer-input").value);
    });

    var input = $("#composer-input");
    input.addEventListener("input", function () { autoGrow(input); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handlePrompt(input.value);
      }
    });

    document.addEventListener("click", function (e) {
      var t = e.target.closest("[data-action]");
      if (t) {
        var action = t.getAttribute("data-action");

        if (action === "reset") {
          if (state.live && API) { API.reset().then(function () { location.reload(); }); }
          else { location.reload(); }
          return;
        }

        if (action === "confirm-req") {
          var card = t.closest(".msg[data-req-card]");
          var req = card && card._req;
          if (!req) return;
          // 不删卡片：确认记录要留在对话里，之后可以回看"我当时确认了什么"
          var actions = $('[data-role="req-actions"]', card);
          if (actions) {
            actions.outerHTML = '<p class="hint" data-role="req-confirmed">已确认 · ' +
              esc(req.household + " 人 / " + req.days + " 天 / " + money(req.budget)) + "</p>";
          }
          generatePlan(req);
          return;
        }

        if (action === "edit-req") {
          var node = t.closest(".msg[data-req-card]");
          if (node && node._req) renderReqEditor(node, node._req);
          return;
        }

        if (action === "apply-edit") {
          var holder = t.closest(".msg");
          var h = parseInt($("#ed-household").value, 10) || 2;
          var d = parseInt($("#ed-days").value, 10) || 7;
          var b = parseFloat($("#ed-budget").value) || 60;
          var mm = parseInt($("#ed-minutes").value, 10) || 45;
          var av = $("#ed-avoid").value.split(/[,，、\s]+/).filter(Boolean).map(function (x) {
            var hit = Object.keys(ALLERGEN_ZH).filter(function (k) { return ALLERGEN_ZH[k] === x; })[0];
            return hit || x;
          });
          var req2 = { household: Math.max(1, Math.min(10, h)), days: Math.max(1, Math.min(14, d)), mealsPerDay: 2, budget: Math.max(1, b), maxMinutes: mm, avoid: av, assumePantry: true };
          holder.remove();
          pushUser("按改后的数字来。");
          generatePlan(req2);
          return;
        }

        if (action === "cancel-edit") {
          var n2 = t.closest(".msg[data-req-card]");
          if (n2 && n2._req) renderReqCard(n2._req);
          return;
        }

        if (action === "quick") {
          handlePrompt(t.getAttribute("data-v"));
          return;
        }

        if (action === "demo") { loadScenario("S1"); return; }
        if (action === "reshuffle") { reshuffle(); return; }

        if (action === "swap") {
          openSwap(parseInt(t.getAttribute("data-day"), 10), t.getAttribute("data-slot"), t);
          return;
        }
        if (action === "pick-swap") {
          applySwap(parseInt(t.getAttribute("data-day"), 10), t.getAttribute("data-slot"), t.getAttribute("data-rid"));
          return;
        }
        if (action === "close-popover") { closeSwap(); return; }

        if (action === "escalate") {
          var choice = t.getAttribute("data-choice");
          t.closest(".msg").remove();
          if (choice === "budget") {
            state.req.budget = Math.ceil(state.shopping.totalPack / 1.05);
            pushUser("把预算提到 " + money(state.req.budget));
          } else if (choice === "days") {
            state.req.days = Math.max(2, state.req.days - 2);
            pushUser("减到 " + state.req.days + " 天");
          } else {
            pushUser("接受重复");
            state.req.strategy = "constraint_relax";
          }
          refreshChips();
          generatePlan(state.req);
          return;
        }
      }

      var sc = e.target.closest("[data-scenario]");
      if (sc) { loadScenario(sc.getAttribute("data-scenario")); return; }

      var tab = e.target.closest("[data-tab]");
      if (tab) {
        var id = tab.getAttribute("data-tab");
        $$(".panel").forEach(function (p) { p.classList.toggle("is-active", p.id === id); });
        $$(".tab").forEach(function (x) { x.classList.toggle("is-active", x === tab); });
        return;
      }

      if (!e.target.closest("#swap-popover") && !e.target.closest('[data-action="swap"]')) {
        if (!$("#swap-popover").hidden) closeSwap();
      }
    });

    document.addEventListener("change", function (e) {
      var box = e.target.closest('.item input[type="checkbox"]');
      if (!box) return;
      var row = box.closest(".item");
      var name = row.getAttribute("data-name");
      state.purchased[name] = box.checked;
      row.setAttribute("data-bought", box.checked ? "true" : "false");
      $("#zone-pill").textContent = state.shopping.items.length + " 项 · " + countBought() + " 已购";
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !$("#swap-popover").hidden) closeSwap();
    });

    window.addEventListener("resize", function () {
      if (popoverTarget && !$("#swap-popover").hidden) positionPopover(popoverTarget.anchor);
    });

    $("#plan-body").addEventListener("scroll", function () {
      if (!$("#swap-popover").hidden) closeSwap();
    });
  }

  function greetLive(h) {
    var backend = (h.backend || "auto") + (h.hasKey ? "" : " · 无 key");
    pushBot(
      "你好，这次是真的在跑 <b>meal_planner</b> 引擎，不是假数据：对话走 Perceive → 计划走 Reason/Action → 清单按货架包装计价 → 四检查点校验。"
    );
    pushSystem("后端 <code>" + esc(backend) + "</code> · 模型 <code>" + esc(h.model || "-") +
      "</code> · 每条回复下面会给出 llm/工具调用次数与 run_id，用来证明它是真的跑过一遍。"
    );
  }

  function boot() {
    initScenarioChips();
    refreshChips();
    wire();
    $("#panel-chat").classList.add("is-active");
    setTimeout(function () { $("#composer-input").focus(); }, 120);

    if (!API) { greet(); return; }
    API.detect().then(function (ok) {
      if (!ok) { greet(); return; }
      state.live = true;
      document.body.setAttribute("data-live", "1");
      var h = API.state;
      var source = $("#chip-source");
      if (source) source.textContent = "真实引擎 · " + (h.backend || "auto");
      var chip = $("#chip-run");
      if (chip) chip.textContent = "后端 " + (h.backend || "auto") + (h.hasKey ? "" : " · 无 key");
      API.bootstrap().then(function (b) {
        Object.keys(b.recipes || {}).forEach(function (id) { D.RECIPES[id] = b.recipes[id]; });
      }).catch(function () { /* 目录拉不到就用按需返回的那几道菜 */ });
      greetLive(h);
    }).catch(function () { greet(); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
