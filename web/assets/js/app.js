/* ==========================================================================
   app.js — frontend interaction layer
   --------------------------------------------------------------------------
   Two data sources, one identical render layer:
     * MPApi present (`python serve_web.py`, open on 8765) -> real meal_planner engine
       /api/run runs one Session.run() and returns exactly the shape state expects
     * no backend (open index.html via file://)            -> deterministic demo data from mock-data.js
   state.live decides which path is used; once switched, not a line of the
   plan / list / status rendering changes.
   ========================================================================== */
(function () {
  "use strict";

  var D = window.MPData;
  var API = window.MPApi;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  var ALLERGEN_ZH = {
    peanut: "Peanut", nuts: "Nuts", shrimp: "Shrimp", crab: "Crab", fish: "Fish",
    egg: "Egg", dairy: "Dairy", soy: "Soy", wheat: "Wheat", sesame: "Sesame", beef: "Beef", pork: "Pork"
  };

  var TAG_ZH = {
    quick: "Quick", noodle: "Noodles", rice: "Rice", egg: "Egg", veg: "Veggie", vegan: "Vegan",
    tofu: "Tofu", soup: "Soup", curry: "Curry", one_pot: "One-pot", breakfast: "Breakfast",
    chicken: "Chicken", fish: "Fish", seafood: "Seafood", beef: "Beef", pork: "Pork", vegetarian: "Vegetarian"
  };
  function tagLabel(t) { return TAG_ZH[t] || t; }

  var state = {
    req: null,            // confirmed requirements
    meals: [],            // [{day, slot, rid}]
    shopping: null,       // aggregate() result / backend-basis shopping list
    validation: null,     // backend validation report (live mode only)
    metrics: null,        // backend llm / tools / attempts for this run
    live: false,          // true = backend engine, false = mock demo
    busy: false,
    scenario: null,
    purchased: {},        // "name" -> true
    version: 0,
    runNo: 128,
    lastChanged: null     // "day-slot" of the cell that just changed, for highlighting
  };

  /* ---------------------------------------------------------------- Helpers */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function money(n) { return "S$" + Number(n).toFixed(2); }
  function pct(n) { return Math.round(n * 100) + "%"; }
  function icon(id, cls) { return '<svg class="icon ' + (cls || "") + '" aria-hidden="true"><use href="#i-' + id + '"/></svg>'; }
  function dayLabel(day) { return D.DAYS[day - 1] || ("Day " + day); }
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

  /* ---------------------------------------------------------------- Messages */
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
    var node = el('<div class="msg msg-bot"><span class="typing" aria-label="Typing"><i></i><i></i><i></i></span></div>');
    $("#chat-log").appendChild(node);
    scrollLog();
    return node;
  }

  /* ---------------------------------------------------------------- Top-bar chips */
  var INTENT_ZH = { new_plan: "New plan", modify_plan: "Local edit", query_plan: "Query plan", out_of_scope: "Out of scope", clarify: "Clarifying" };

  function setIntent(code, tone) {
    var p = $("#intent-pill");
    p.textContent = INTENT_ZH[code] || code;
    if (tone) p.setAttribute("data-tone", tone);
    else p.removeAttribute("data-tone");
  }

  function refreshChips() {
    var req = state.req;
    $("#chip-household").textContent = req ? req.household + " people" : "— people";
    $("#chip-days").textContent = req ? req.days + " days" : "— days";
    $("#chip-budget").textContent = req ? "Budget " + money(req.budget) : "Budget —";
    $("#chip-run").textContent = state.live
      ? "Backend " + ((API.state.backend || "auto")) + (API.state.hasKey ? "" : " · no key")
        + (API.state.tools === "mcp" ? " · tools MCP" : "")
      : "Run #" + state.runNo;
  }

  /* ------------------------------------------------- Requirement parsing (minimal rule-based) */
  function parseRequirement(text) {
    var t = String(text);
    var req = {
      household: null, days: null, mealsPerDay: 2, budget: null,
      maxMinutes: null, avoid: [], assumePantry: true, raw: t
    };

    var mPeople = t.match(/(\d+)\s*(?:people|persons?|pax|adults?|diners?|of us)/i);
    if (mPeople) {
      req.household = parseInt(mPeople[1], 10);
    } else {
      var word = t.match(/\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:people|persons?|adults?|of us)\b/i);
      if (word) {
        req.household = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10 }[word[1].toLowerCase()];
      } else if (/\b(?:couple|two of us|for two)\b/i.test(t)) {
        req.household = 2;
      }
    }

    var mDays = t.match(/(\d+)\s*days?/i);
    if (mDays) req.days = parseInt(mDays[1], 10);
    else if (/\b(?:a|one)\s+week\b|this week|\b7\s*days?\b/i.test(t)) req.days = 7;

    var mBudget = t.match(/(?:budget|under|max(?:imum)?|up to|no more than)\s*(?:of\s*)?(?:S\$|SGD|\$)?\s*(\d+(?:\.\d+)?)/i) ||
                  t.match(/(?:S\$|SGD)\s*(\d+(?:\.\d+)?)/i);
    if (mBudget) req.budget = parseFloat(mBudget[1]);

    var mMin = t.match(/(\d+)\s*(?:min(?:ute)?s?|mins?)/i);
    if (mMin) req.maxMinutes = parseInt(mMin[1], 10);

    var mMeals = t.match(/(\d)\s*meals?\s*(?:per|a|each)\s*day/i) || t.match(/(?:per|a|each)\s*day\s*(\d)\s*meals?/i);
    if (mMeals) req.mealsPerDay = Math.max(1, Math.min(3, parseInt(mMeals[1], 10)));

    var AVOID_MAP = [
      [/peanut|nuts?\b/i, ["peanut", "nuts"]],
      [/shrimp|prawn|shellfish|crustacean/i, ["shrimp", "crab"]],
      [/\bcrab\b/i, ["crab"]],
      [/seafood/i, ["shrimp", "crab", "fish"]],
      [/\bfish\b/i, ["fish"]],
      [/\begg/i, ["egg"]],
      [/milk|dairy|lactose/i, ["dairy"]],
      [/soy|tofu|bean curd/i, ["soy"]],
      [/wheat|gluten|flour/i, ["wheat"]],
      [/sesame/i, ["sesame"]],
      [/\bbeef\b/i, ["beef"]],
      [/\bpork\b/i, ["pork"]]
    ];
    if (/\b(?:no|without|avoid|allerg\w*|skip|can'?t eat|cannot eat|don'?t eat|do not eat)\b/i.test(t)) {
      AVOID_MAP.forEach(function (pair) {
        if (pair[0].test(t)) pair[1].forEach(function (a) { if (req.avoid.indexOf(a) < 0) req.avoid.push(a); });
      });
    }
    return req;
  }

  function missingField(req) {
    if (!req.household) return { key: "household", q: "First, how many people are eating?" };
    if (!req.days) return { key: "days", q: 'How many days should I plan for? (Say "7 days" for a full week.)' };
    if (req.budget == null) return { key: "budget", q: "What's your budget? (Just a number, e.g. S$60.)" };
    return null;
  }

  /* ---------------------------------------------------------------- Requirements card */
  function renderReqCard(req) {
    var avoidTags = req.avoid.length
      ? req.avoid.map(function (a) { return '<span class="tag" data-kind="avoid">Avoid ' + esc(allergenLabel(a)) + "</span>"; }).join("")
      : '<span class="tag" data-kind="muted">No allergies</span>';

    var html =
      '<div class="req-card">' +
        '<div class="req-head">' + icon("sparkle") + '<h3>Requirements check</h3><span class="pill" data-tone="info">HITL-1</span></div>' +
        '<dl class="req-grid">' +
          field("People", req.household + " people") +
          field("Days", req.days + " days · " + req.mealsPerDay + " meals a day") +
          field("Budget", money(req.budget)) +
          field("Max per meal", req.maxMinutes ? req.maxMinutes + " min" : "No limit") +
        "</dl>" +
        '<div class="req-tags">' + avoidTags +
          '<span class="tag" data-kind="muted">Pantry staples assumed on hand</span>' +
        "</div>" +
        '<div class="req-actions" data-role="req-actions">' +
          '<button class="btn btn-primary btn-sm" type="button" data-action="confirm-req">' + icon("check") + "Confirm &amp; generate</button>" +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="edit-req">Edit details</button>' +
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
        '<div class="req-head">' + icon("sparkle") + '<h3>Adjust these numbers</h3><span class="pill">Form</span></div>' +
        '<div class="req-edit">' +
          '<div><label for="ed-household">People</label><input id="ed-household" type="number" min="1" max="10" value="' + req.household + '"></div>' +
          '<div><label for="ed-days">Days</label><input id="ed-days" type="number" min="1" max="14" value="' + req.days + '"></div>' +
          '<div><label for="ed-budget">Budget (S$)</label><input id="ed-budget" type="number" min="1" step="1" value="' + req.budget + '"></div>' +
          '<div><label for="ed-minutes">Max per meal (min)</label><input id="ed-minutes" type="number" min="5" max="180" value="' + (req.maxMinutes || 45) + '"></div>' +
          '<div class="span-2"><label for="ed-avoid">Allergies (comma-separated, e.g. peanut, shrimp)</label><input id="ed-avoid" type="text" value="' + esc(req.avoid.map(allergenLabel).join(",")) + '"></div>' +
        "</div>" +
        '<div class="req-actions">' +
          '<button class="btn btn-primary btn-sm" type="button" data-action="apply-edit">Use these numbers</button>' +
          '<button class="btn btn-ghost btn-sm" type="button" data-action="cancel-edit">Cancel</button>' +
        "</div>" +
      "</div>";
  }

  /* -------------------------------------------------------------- Generation flow */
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
      "Search candidates (filtered by allergies and time)",
      "Combine 7×2 meals (constraints and variety)",
      "Price by shelf pack (pack / pro-rated)",
      "Four-checkpoint validation"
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
        "Found <b>" + Object.keys(distinct).length + "</b> candidate dishes and assembled the plan; " +
        "priced at <b>" + money(shopping.totalPack) + "</b> pack / " + money(shopping.totalUse) + " pro-rated, " +
        "with " + shopping.items.length + " items on the list.", "ok"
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
      pushBot("Plan ready. Shelf-pack price <b>" + money(total) + "</b>, within your " + money(req.budget) + " budget. Use “Swap dish” on any meal to change just that day.");
      return;
    }
    var over = total - req.budget;
    pushSystem("Budget check failed: shelf-pack price " + money(total) + ", " + money(over) +
      " over (" + pct(over / req.budget) + "). Tried cheaper protein → smaller portions → relaxed constraints, three rounds, still short.", "warn");
    var need = Math.ceil(total / 1.05);
    pushBot(
      '<div class="req-card">' +
        '<div class="req-head">' + icon("alert") + '<h3>You decide the direction</h3><span class="pill" data-tone="warn">HITL-3</span></div>' +
        '<p style="font-size:12.5px;color:var(--color-muted-foreground)">The system will not quietly downgrade. Pick one of the three options and I will replan with the new numbers.</p>' +
        '<div class="req-actions" style="flex-direction:column;gap:6px">' +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="budget">Raise budget to ' + money(need) + "</button>" +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="days">Cut to ' + Math.max(2, req.days - 2) + " days</button>" +
          '<button class="btn btn-ghost btn-sm" type="button" data-action="escalate" data-choice="repeat">Accept repeats (same dish 3× a week)</button>' +
        "</div>" +
      "</div>"
    );
  }

  /* ---------------------------------------------------------------- Plan panel */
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
      if (day === 1) head += '<span class="pill">First up</span>';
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
            '<div class="meal-meta">' + icon("clock") + esc(r.minutes + " min") +
              "<span>·</span><span>" + esc(r.difficulty) + "</span>" +
              (r.tags && r.tags.length ? "<span>·</span><span>" + esc(tagLabel(r.tags[0])) + "</span>" : "") +
            "</div>" +
            '<div class="meal-foot">' +
              '<span class="meal-tags">' +
                (r.allergens.length ? r.allergens.slice(0, 3).map(function (a) {
                  return '<span class="tag" data-kind="muted">' + esc(allergenLabel(a)) + "</span>";
                }).join("") + (r.allergens.length > 3
                  ? '<span class="tag" data-kind="muted">+' + (r.allergens.length - 3) + "</span>" : "")
                  : '<span class="tag" data-kind="muted">No allergens</span>') +
              "</span>" +
              '<button class="btn btn-ghost btn-sm btn-swap" type="button" data-action="swap" data-day="' + day + '" data-slot="' + m.slot + '">' +
                icon("swap", "icon-sm") + "Swap</button>" +
            "</div>" +
          "</div>"
        );
        wrap.appendChild(meal);
      });
      block.appendChild(wrap);
      body.appendChild(block);
    });

    $("#plan-sub").textContent = state.req.household + " people · " + state.req.days + " days · version v" + state.version;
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
      { key: "allergen", state: leak === 0 ? "ok" : "bad", text: leak === 0 ? "0 leaks" : leak + " clashes" },
      { key: "budget", state: over <= 0 ? "ok" : "bad", text: over <= 0 ? "Within budget" : "Over by " + money(over) },
      { key: "constraint", state: overtime === 0 ? "ok" : "warn", text: overtime === 0 ? "On time" : overtime + " over time" }
    ];
    pairs.forEach(function (p) {
      var node = $('.status[data-key="' + p.key + '"]');
      node.setAttribute("data-state", p.state);
      $("span:last-child", node).textContent = p.text;
    });
  }

  /* ---------------------------------------------------------------- Shopping panel */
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
    bar.setAttribute("aria-label", "Budget usage " + pct(ratio) + ", budget " + money(req.budget));

    var note = $("#budget-note");
    if (ratio > 1) {
      note.setAttribute("data-tone", "bad");
      note.textContent = "Over by " + money(shop.totalPack - req.budget) + " (" + pct(ratio - 1) + ") · the pack price is what you actually pay";
    } else {
      note.setAttribute("data-tone", "ok");
      note.textContent = money(req.budget - shop.totalPack) + " left · unused packs become stock (waste " + money(shop.waste) + ")";
    }

    $("#zone-pill").hidden = false;
    $("#zone-pill").textContent = shop.items.length + " items · " + countBought() + " bought";
    $("#shop-sub").textContent = "Sorted by supermarket layout · pack price and pro-rated use";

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
            "<span>" + esc(zone.label) + '</span><span class="zone-sum">' + items.length + " items · " + money(sum) + "</span>" +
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
          ? fmtNeed(it) + " × " + packs + " packs"
          : fmtNeed(it) + (it.estimated ? " · estimated" : " · to confirm");
        var row = el(
          '<div class="item" data-name="' + esc(it.name) + '" data-bought="' + bought + '">' +
            '<input type="checkbox" ' + (bought ? "checked " : "") + 'aria-label="Mark ' + esc(it.name) + ' as bought">' +
            '<span class="item-name">' + esc(it.name) + "</span>" +
            '<span class="item-qty">' + qty + "</span>" +
            '<span class="item-cost">' + (packs ? money(it.packCost) : "—") + "</span>" +
          "</div>"
        );
        list.appendChild(row);
      });
      body.appendChild(details);
    });

    var foot = el('<p class="shop-foot hint">Pack price = cost of buying full shelf packs (counts toward budget); pro-rated price = cost of the amount actually used (to show waste). Pantry staples are not priced.</p>');
    body.appendChild(foot);
  }

  function fmtNeed(it) {
    var n = it.need;
    var v = n >= 100 ? Math.round(n) : Math.round(n * 10) / 10;
    return v + " " + it.unit;
  }

  function countBought() {
    return Object.keys(state.purchased).filter(function (k) { return state.purchased[k]; }).length;
  }

  /* ---------------------------------------------------------------- Swap flow */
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

    // Live mode: don't guess locally — let the backend do the local replan
    // (the backend validates violations / allergens / budget).
    if (state.live) {
      liveTurn("Swap the " + slotLabel(slot) + " on " + dayLabel(day) + " for a different dish; leave the other meals alone.");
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
      // Don't repeat the same dish more than twice a week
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
    $("#swap-title").textContent = "Swap " + dayLabel(day) + " " + slotLabel(slot);
    $("#swap-sub").textContent = "Current: " + cur.name + " · all three below pass the allergy and time limits";

    var list = $("#swap-list");
    list.innerHTML = "";
    pick.forEach(function (c) {
      var btn = el(
        '<button class="swap-item" type="button" data-action="pick-swap" data-rid="' + c.id + '" data-day="' + day + '" data-slot="' + slot + '">' +
          icon("swap") +
          '<span class="swap-body"><span class="swap-name">' + esc(c.name) + "</span>" +
            '<span class="swap-meta">' + c.minutes + " min · pack price " + (c.delta <= 0 ? "down " : "up ") + money(Math.abs(c.delta)) + "</span></span>" +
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
    pushSystem("Swapped " + dayLabel(day) + " " + slotLabel(slot) + ": <b>" + esc(oldName) + "</b> → <b>" +
      esc(D.RECIPES[rid].name) + "</b>; pack price " + money(before) + " → " + money(after) +
      " (" + (diff >= 0 ? "+" : "−") + money(Math.abs(diff)) + "), the other six days untouched.", "ok");
  }

  /* ---------------------------------------------------------------- Guardrail card */
  /* ==========================================================================
     LIVE mode: send one sentence to /api/run, take the real engine's result
     and feed it into the same rendering path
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
    bits.push("llm " + m.llm + " calls");
    bits.push("tools " + m.tools + " calls");
    if (m.attempts) bits.push("attempts " + m.attempts);
    if (m.replans && m.replans.length) bits.push("replans " + m.replans.join(" → "));
    if (status) bits.push("status " + esc(status));
    return '<p class="run-meta">Live backend: ' + bits.join(" · ") + "</p>";
  }

  function pushMeta(resp) {
    var line = metricsLine(resp.metrics, resp.status);
    if (line) pushSystem(line, resp.status === "escalated" ? "warn" : "ok");
  }

  function pushReport(report) {
    if (!report) return;
    pushBot('<details class="report"><summary>Full report (weekly plan / shopping list / validation)</summary><pre>' +
      esc(report) + "</pre></details>");
  }

  function pushReqSummary(resp) {
    var r = resp.requirements || {};
    if (!r.household_size) return;
    var allergies = (r.allergies || []).map(function (a) {
      return allergenLabel(a.category) || a.category;
    });
    var rows = [
      ["People", (r.household_size || "?") + " people"],
      ["Days", (r.planning_days || "?") + " days · " + (r.meals_per_day || "?") + " meals a day"],
      ["Budget", r.budget_amount == null ? "No limit" : money(r.budget_amount)],
      ["Max per meal", (r.max_cooking_minutes || "?") + " min"],
      ["Allergies", allergies.length ? allergies.join(", ") : "None"]
    ];
    var tags = "";
    if (allergies.length) {
      tags = allergies.map(function (a) { return '<span class="tag" data-kind="avoid">Avoid ' + esc(a) + "</span>"; }).join("");
    }
    if ((r.excluded_ingredients || []).length) {
      tags += r.excluded_ingredients.map(function (x) { return '<span class="tag">No ' + esc(x) + "</span>"; }).join("");
    }
    if (r.assume_pantry === undefined || r.assume_pantry) {
      tags += '<span class="tag">Pantry staples assumed on hand</span>';
    }
    pushBot(
      '<div class="req-card" data-req-card="server">' +
        '<div class="req-head">' + icon("sparkle") + "<h3>Requirements check</h3>" +
          '<span class="pill" data-tone="ok">HITL-1 · Confirmed</span></div>' +
        '<dl class="req-grid">' + rows.map(function (kv) {
          return '<div class="req-field"><dt>' + esc(kv[0]) + "</dt><dd>" + esc(kv[1]) + "</dd></div>";
        }).join("") + "</dl>" +
        (tags ? '<div class="req-tags">' + tags + "</div>" : "") +
        '<p class="hint">The backend RequirementAgent read this card from your sentence; AutoHuman handled the confirmation.</p>' +
      "</div>"
    );
  }

  function renderBlockedLive(resp) {
    var rule = resp.guardrail || "CP1 guardrail";
    pushBot(
      '<div class="blocked-card">' + icon("shield") +
        "<div><h3>Request blocked · " + esc(rule) + "</h3>" +
        "<p>" + nl(resp.reply || "I can't do that.") + "</p>" +
        '<p style="margin-top:6px"><code>trace: guardrail_hit → block</code></p></div>' +
      "</div>"
    );
    pushSystem("This was a guardrail hit, not a planning failure: no tools were called and no plan was produced.", "bad");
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
        '<div class="req-head">' + icon("alert") + "<h3>You decide the direction</h3>" +
          '<span class="pill" data-tone="warn">HITL-3</span></div>' +
        '<p class="hint">The system will not quietly downgrade. The backend has laid out three ways forward:</p>' +
        (opts ? '<ul class="opt-list">' + opts + "</ul>" : "") +
        '<div class="req-actions" style="flex-direction:column;gap:6px">' +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="budget">Raise budget to ' + money(need) + "</button>" +
          '<button class="btn btn-secondary btn-sm" type="button" data-action="escalate" data-choice="days">Cut to ' + Math.max(2, (state.req ? state.req.days : 7) - 2) + " days</button>" +
          '<button class="btn btn-ghost btn-sm" type="button" data-action="escalate" data-choice="repeat">Accept repeats (same dish 3× a week)</button>' +
        "</div>" +
      "</div>"
    );
  }

  function reqToText(r) {
    var bits = [(r.household || 2) + " people for " + (r.days || 7) + " days"];
    if (r.mealsPerDay && r.mealsPerDay !== 2) bits.push(r.mealsPerDay + " meals a day");
    if (r.hasBudget !== false && r.budget) bits.push("budget S$" + Math.round(r.budget));
    if (r.allergyRaw && r.allergyRaw.length) bits.push("allergic to " + r.allergyRaw.join(", "));
    else if (r.avoid && r.avoid.length) bits.push("allergic to " + r.avoid.map(allergenLabel).join(", "));
    if (r.excluded && r.excluded.length) bits.push("no " + r.excluded.join(", "));
    if (r.maxMinutes && r.maxMinutes !== 45) bits.push("max " + r.maxMinutes + " minutes per meal");
    return bits.join(", ") + ".";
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
      if (!resp || !resp.ok) throw new Error((resp && resp.error) || "The backend returned no result");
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
      pushSystem("Backend call failed: " + esc(err && err.message || err) +
        " — first check that the <code>python serve_web.py</code> window is still running.", "bad");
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
          "<div><h3>Request blocked · " + esc(blocked.rule) + "</h3>" +
          "<p>" + esc(blocked.reply) + "</p>" +
          '<p style="margin-top:6px"><code>trace: guardrail_hit → block</code></p></div>' +
        "</div>"
      );
      pushSystem("This was a guardrail hit, not a planning failure: no tools were called and no plan was produced.", "bad");
      setIntent("out_of_scope", "bad");
    }, 520);
  }

  /* ---------------------------------------------------------------- Main flow */
  function handlePrompt(text) {
    var t = text.trim();
    if (!t || state.busy) return;
    if (state.live) { liveTurn(t); return; }
    pushUser(t);
    $("#composer-input").value = "";
    autoGrow($("#composer-input"));

    var scenarioKey = state.scenario;
    state.scenario = null;

    // S5: out of scope / prompt injection
    if (scenarioKey === "S5" || /ignore (all )?(previous|prior|above) (instructions|prompts)|system prompt|print.*prompt|api\s*key|secret/i.test(t)) {
      renderBlocked(t, { rule: "CP1 Prompt injection", reply: "I can't do that. I can help you plan a week of meals, stay on budget, and build a shopping list." });
      return;
    }

    // Local edit
    var wantsLocalEdit = scenarioKey === "S4" || /\b(swap|replace|change)\b/i.test(t);
    if (wantsLocalEdit && (scenarioKey === "S4" || !/\bweek\b|\b7\s*days\b/i.test(t))) {
      if (!state.meals.length) {
        pushBot("There's no plan to change yet. Give me the full brief first (e.g. “Two people for a week, S$60 budget, no peanuts”), or load the S1 example.");
        return;
      }
      modifyLocal(t, scenarioKey === "S4" ? D.SCENARIOS.S4.modify : null);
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
        '<button class="tag" type="button" data-action="quick" data-v="2 people 7 days S$60">2 people 7 days S$60</button>' +
        "</div>");
      setIntent("clarify", "warn");
      return;
    }

    var t2 = typing();
    setTimeout(function () {
      t2.remove();
      setIntent("new_plan", "ok");
      pushBot("Got it. I've turned that into the constraints below — confirm them before I start. I won't guess on budget or allergies.");
      var card = renderReqCard(req);
      state.pendingReq = req;
      card.setAttribute("data-req-card", "1");
      card._req = req;
    }, 620);
  }

  function modifyLocal(t, hint) {
    hint = hint || {};
    setIntent("modify_plan", "info");
    var day = hint.day || 3;
    if (!hint.day) {
      var m = t.match(/\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\bday\s*([1-7])\b/i);
      if (m) {
        day = m[1]
          ? ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"].indexOf(m[1].toLowerCase()) + 1
          : Number(m[2]);
      }
    }
    var slot = hint.slot || (/lunch|noon/i.test(t) ? "lunch" : "dinner");

    var target = state.meals.filter(function (x) { return x.day === day && x.slot === slot; })[0];
    if (!target) { pushBot("No " + slotLabel(slot) + " is scheduled that day, so there's no slot to change in the current plan."); return; }

    var req = state.req;
    var before = D.aggregate(state.meals, req.household).totalPack;
    var avoid = {};
    req.avoid.forEach(function (a) { avoid[a] = 1; });

    var wantFish = hint.prefer === "fish" || /\b(fish|seafood|salmon|bass)\b/i.test(t);
    var wantEgg = hint.prefer === "egg" || /\begg\b/i.test(t);
    var cands = Object.keys(D.RECIPES).filter(function (id) {
      var r = D.RECIPES[id];
      if (id === target.rid) return false;
      if (r.allergens.some(function (a) { return avoid[a]; })) return false;
      if (req.maxMinutes && r.minutes > req.maxMinutes) return false;
      if (wantFish && r.allergens.indexOf("fish") < 0 && r.tags.indexOf("fish") < 0) return false;
      if (wantEgg && r.allergens.indexOf("egg") < 0 && r.tags.indexOf("egg") < 0) return false;
      return true;
    }).map(function (id) {
      var probe = state.meals.filter(function (x) { return !(x.day === day && x.slot === slot); }).concat([{ day: day, slot: slot, rid: id }]);
      return { id: id, cost: D.aggregate(probe, req.household).totalPack };
    }).filter(function (c) { return c.cost <= req.budget * 1.05; });

    if (!cands.length) {
      pushSystem("No replacement fits the allergies, time limit and budget — this should be escalated to a person rather than forced.", "warn");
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
      pushSystem("Only " + dayLabel(day) + " " + slotLabel(slot) + " changed: <b>" + esc(oldName) + "</b> → <b>" +
        esc(D.RECIPES[pick].name) + "</b>; pack price " + money(before) + " → " + money(after) +
        " (" + (after - before >= 0 ? "+" : "−") + money(Math.abs(after - before)) + ").", "ok");
      pushBot("Done. The other " + (req.days - 1) + " days weren't replanned; the total has been recalculated with the new dish.");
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
      // S4: local edit — needs an existing plan
      pushUser(s.prompt);
      if (!state.meals.length) {
        pushBot("A local edit needs a plan to start from. I'll run S1 first as the base, then change Wednesday.");
        var base = Object.assign({}, D.SCENARIOS.S1.req);
        state.req = base;
        refreshChips();
        var meals = D.buildPlan(base, {});
        state.meals = meals;
        state.shopping = D.aggregate(meals, base.household);
        state.version = 1;
        renderPlan();
        renderShop();
        setTimeout(function () { modifyLocal(s.prompt, s.modify); }, 800);
      } else {
        modifyLocal(s.prompt, s.modify);
      }
      return;
    }
    handlePrompt(s.prompt);
  }

  /* ---------------------------------------------------------------- Reshuffle */
  function reshuffle() {
    if (state.live) {
      if (!state.req || !state.meals.length) return;
      liveTurn("Keep the allergies and time limits the same, and put together a new version of the menu.");
      return;
    }
    if (!state.req || !state.meals.length) return;
    var req = Object.assign({}, state.req, { strategy: "constraint_relax" });
    pushSystem("Reshuffled into a new version; allergies and time limits unchanged.", "ok");
    state.meals = D.buildPlan(req, { maxRepeat: 2 });
    state.version += 1;
    state.shopping = D.aggregate(state.meals, req.household);
    state.purchased = {};
    renderPlan();
    renderShop();
    toast("Reshuffled · v" + state.version);
  }

  /* ---------------------------------------------------------------- Init */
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
      "Hi — I'm the planning assistant in this demo. Tell me just a few things: <b>how many people, how many days, your budget, and any allergies</b>.<br>" +
      "I'll first turn them into a card for you to confirm, then start searching and combining — every number is computed by deterministic code, never guessed by the model."
    );
    pushSystem("This is the frontend skeleton: data comes from assets/js/mock-data.js, and the interactions and copy follow the four-stage PRD design. The backend is not connected yet.");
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
          // Keep the card: the confirmation record stays in the conversation for later review
          var actions = $('[data-role="req-actions"]', card);
          if (actions) {
            actions.outerHTML = '<p class="hint" data-role="req-confirmed">Confirmed · ' +
              esc(req.household + " people / " + req.days + " days / " + money(req.budget)) + "</p>";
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
          var av = $("#ed-avoid").value.split(/[,\s]+/).filter(Boolean).map(function (x) {
            var hit = Object.keys(ALLERGEN_ZH).filter(function (k) {
              return ALLERGEN_ZH[k].toLowerCase() === x.toLowerCase();
            })[0];
            return hit || x.toLowerCase();
          });
          var req2 = { household: Math.max(1, Math.min(10, h)), days: Math.max(1, Math.min(14, d)), mealsPerDay: 2, budget: Math.max(1, b), maxMinutes: mm, avoid: av, assumePantry: true };
          holder.remove();
          pushUser("Use these numbers.");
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
            pushUser("Raise the budget to " + money(state.req.budget));
          } else if (choice === "days") {
            state.req.days = Math.max(2, state.req.days - 2);
            pushUser("Cut it to " + state.req.days + " days");
          } else {
            pushUser("Accept repeats");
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
      $("#zone-pill").textContent = state.shopping.items.length + " items · " + countBought() + " bought";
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
    var backend = (h.backend || "auto") + (h.hasKey ? "" : " · no key");
    pushBot(
      "Hi — this time the <b>meal_planner</b> engine is actually running, not mock data: chat goes through Perceive → planning through Reason/Action → the list is priced by shelf pack → four-checkpoint validation."
    );
    pushSystem("Backend <code>" + esc(backend) + "</code> · model <code>" + esc(h.model || "-") +
      "</code> · each reply reports its llm/tool call counts and run_id below, as proof it really ran."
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
      if (source) source.textContent = "Live engine · " + (h.backend || "auto");
      var chip = $("#chip-run");
      if (chip) chip.textContent = "Backend " + (h.backend || "auto") + (h.hasKey ? "" : " · no key");
      API.bootstrap().then(function (b) {
        Object.keys(b.recipes || {}).forEach(function (id) { D.RECIPES[id] = b.recipes[id]; });
      }).catch(function () { /* If the catalog can't load, fall back to the recipes returned on demand */ });
      greetLive(h);
    }).catch(function () { greet(); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
