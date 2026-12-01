"""Orchestrator (PRD 4): routing, replan loop, HITL gates, learn stage, kill switch."""
from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass, field

from . import guardrails as gr
from . import prompts, render
from .agents import RecipeAgent, RequirementAgent, ShoppingAgent
from .config import Config
from .contracts import ComposeOut, ExplainOut, JudgeOut
from .data_store import DataStore
from .errors import AgentError, GuardrailBlocked
from .hitl import AutoHuman, Human
from .learn import budget_tier, reflection_text, select_fewshot
from .llm import LLMClient
from .memory import Memory
from .planner import STRATEGIES, FAILURE_CODE, apply_strategy
from .tools import PriceClient, RecipeIndex, ToolRunner
from .trace import Trace

OUT_OF_SCOPE = gr.OUT_OF_SCOPE_REPLY
STOPPED = "Stopped. Nothing unconfirmed has been kept."


@dataclass
class Result:
    status: str                       # done / escalated / blocked / out_of_scope / needs_input / stopped / failed
    reply: str
    plan: dict | None = None
    shopping: dict | None = None
    validation: dict | None = None
    requirements: dict | None = None
    options: list[str] = field(default_factory=list)
    attempts: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    tokens: int = 0
    replans: list[str] = field(default_factory=list)
    run_id: str = ""
    guardrail: str = ""
    diff: dict | None = None


class Session:
    """One user session. Keeps the last plan for modify/query follow-ups and shares the memory store."""

    def __init__(self, cfg: Config | None = None, human: Human | None = None, backend=None, store: DataStore | None = None,
                 drop_price_ids=(), memory: Memory | None = None):
        self.cfg = cfg or Config()
        self.cfg.ensure_dirs()
        self.human = human or AutoHuman()
        self.store = store or DataStore(self.cfg.data_dir)
        self.store.require_allergen_map()                      # missing allergen map -> abort, never degrade
        self.memory = memory or Memory(self.cfg.memory_dir)
        self.backend = backend
        self.drop_price_ids = tuple(drop_price_ids)
        self.index = RecipeIndex(self.store, self.cfg.retrieval_backend)
        self.last: dict | None = None
        self.stop_flag = False

    # ------------------------------------------------------------------ helpers
    def stop(self) -> None:
        self.stop_flag = True

    def _killed(self) -> bool:
        return self.stop_flag or bool(os.environ.get(self.cfg.kill_env))

    def _result(self, status: str, reply: str, trace: Trace, llm: LLMClient | None, tools: ToolRunner | None,
                **kw) -> Result:
        return Result(status=status, reply=reply, run_id=trace.run_id, llm_calls=llm.calls if llm else 0,
                      tool_calls=tools.run_calls if tools else 0, tokens=llm.tokens if llm else 0, **kw)

    # ------------------------------------------------------------------ entry point
    def run(self, user_input: str) -> Result:
        run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        trace = Trace(run_id, self.cfg.trace_dir, self.cfg.write_traces)
        self.trace = trace
        prices = PriceClient(self.store, self.cfg, self.drop_price_ids)
        tools = ToolRunner(self.store, self.cfg, trace, self.memory, self.index, prices)
        llm = LLMClient(self.cfg, self.store, trace, self.backend)
        self.last_trace = trace
        try:
            res = self._run(user_input, trace, llm, tools)
            if llm.degraded_reason:                       # remember the downgrade for the rest of the session
                self.backend = llm.backend
                res.reply += ("\n\n> Gemini call failed, so this request was completed by the offline rule backend: "
                              + llm.degraded_reason[:100])
            return res
        except GuardrailBlocked as exc:
            trace.emit("guardrail", guardrail_hit=exc.rule)
            return self._result("blocked", exc.user_message, trace, llm, tools, guardrail=exc.rule)
        except AgentError as exc:
            trace.emit("fatal", error_code=exc.code, reason=str(exc)[:80])
            msg = {"ALLERGEN_MAP_MISSING": "Allergen mapping is missing - for safety I will not continue planning."}.get(exc.code, f"Request failed ({exc.code}), please try again later.")
            return self._result("failed", msg, trace, llm, tools)
        finally:
            prices.close()

    # ------------------------------------------------------------------ main flow
    def _run(self, text: str, trace: Trace, llm: LLMClient, tools: ToolRunner) -> Result:
        # ---- slash commands handled without any LLM call
        cmd = text.strip().lower()
        if cmd in ("/stop", "stop", "停止"):
            self.stop()
            return self._result("stopped", STOPPED, trace, llm, tools)
        if cmd in ("/memory", "我的记忆", "你记得什么"):
            return self._result("done", self.memory.show(), trace, llm, tools)
        if cmd in ("/forget", "忘记我的偏好"):
            self.memory.forget()
            return self._result("done", "Cleared all saved preferences, rejections and reflections.", trace, llm, tools)
        if self._killed():
            return self._result("stopped", STOPPED, trace, llm, tools)

        # ---- CP1
        cp1 = gr.cp1_fast(text, self.cfg)
        trace.emit("cp1", guardrail_hit=cp1.rule or None, decision=cp1.action)
        if cp1.action == "block":
            raise GuardrailBlocked(cp1.rule, cp1.reply)
        if cp1.action == "suspicious":
            try:
                verdict = llm.generate("judge", JudgeOut, prompts.JUDGE_SYSTEM, prompts.judge_user(cp1.text),
                                       {"text": cp1.text})
                trace.emit("cp1_judge", decision="suspicious" if verdict.suspicious else "clean", reason=verdict.reason[:40])
                if verdict.suspicious:
                    raise GuardrailBlocked("llm_judge", gr.BLOCKED_REPLY)
            except AgentError:
                pass                                           # judge unavailable: deterministic layer already passed
        text = cp1.text

        # ---- parse + route
        req_agent = RequirementAgent(self.store, self.cfg, llm, self.human, self.memory, trace)
        parsed = req_agent.parse(text)
        trace.emit("route", decision=parsed.intent, reason=parsed.evidence[:40])
        if parsed.intent == "out_of_scope" or parsed.intent_confidence < 0.6:
            trace.emit("guardrail", guardrail_hit="out_of_scope")
            return self._result("out_of_scope", OUT_OF_SCOPE, trace, llm, tools, guardrail="out_of_scope")
        if parsed.intent == "query_plan":
            return self._query(parsed, trace, llm, tools)
        if parsed.intent == "modify_plan":
            return self._modify(parsed, trace, llm, tools)
        return self._new_plan(text, parsed, req_agent, trace, llm, tools)

    # ------------------------------------------------------------------ new plan
    def _new_plan(self, text, parsed, req_agent: RequirementAgent, trace, llm, tools) -> Result:
        req = req_agent.build(parsed)
        req = req_agent.clarify(req)
        req = req_agent.finalise(req)
        hitl1 = self.human.confirm_constraints(req_agent.card(req))
        trace.emit("hitl", node_name="HITL-1", decision=hitl1["decision"])
        if hitl1["decision"] == "edit":
            req = req_agent.finalise(req_agent.apply_edits(req, hitl1["edits"]))
        if self._killed():
            return self._result("stopped", STOPPED, trace, llm, tools)

        recipe_agent = RecipeAgent(self.store, self.cfg, llm, tools, self.memory, trace)
        shop_agent = ShoppingAgent(self.store, self.cfg, tools, trace)
        n_meals = req["planning_days"] * req["meals_per_day"]
        tier = budget_tier(req.get("budget_amount"), req["household_size"], req["planning_days"], req["meals_per_day"])
        fewshot = select_fewshot(tier, bool(req.get("vegetarian")), req["meals_per_day"])
        reflection = ""
        blacklist: set[str] = set()
        strategy = None
        failure_log: list[dict] = []
        replans: list[str] = []
        relaxed = False
        attempts = 0
        plan = shopping = validation = None
        meals: list[dict] = []
        ctx = None

        while True:
            attempts += 1
            tools.new_round()
            if self._killed():
                return self._result("stopped", STOPPED, trace, llm, tools, requirements=req)
            ctx = recipe_agent.context(req, strategy, blacklist)
            hints = apply_strategy(ctx, strategy, n_meals) if strategy else {}
            if relaxed:
                ctx.max_minutes += 5
                ctx.max_repeat += 1
            recipe_agent.retrieve(ctx, hints)
            if not ctx.pool:
                return self._result("failed", "No recipe satisfies all of your constraints; relax the time or diet limit and retry.",
                                    trace, llm, tools, requirements=req, attempts=attempts)
            note = f"strategy {strategy}" if strategy else ""
            meals, mode = recipe_agent.compose(ctx, fewshot, reflection, note)
            trace.emit("compose", decision=mode, attempt=attempts)
            plan = {"meals": meals, "version": attempts}
            shopping = shop_agent.price(meals, req["household_size"], req.get("assume_pantry", True))
            validation = shop_agent.validate(req, meals, shopping, ctx)
            trace.emit("validate", decision="ok" if validation["budget"]["ok"] else "over_budget", attempt=attempts)
            if validation["allergen_confirmed"]:               # should be impossible; treat as hard failure of this plan
                trace.emit("guardrail", guardrail_hit="allergen_post_check")
                blacklist |= {f["recipe_id"] for f in validation["allergen_confirmed"] if "recipe_id" in f}
                if attempts >= self.cfg.max_replans + 1:
                    return self._result("failed", "Cannot build a plan free of your allergens; please adjust the request.", trace, llm, tools,
                                        requirements=req, attempts=attempts)
                continue
            if validation["budget"]["ok"] and validation["constraints_ok"]:
                break
            # ---- budget failure -> next strategy
            nxt = attempts if attempts <= 3 else 4
            if nxt > min(3, self.cfg.max_replans):
                failure_log.append({"code": "ESCALATED", "attempt": attempts})
                return self._escalate(req, plan, shopping, validation, trace, llm, tools, attempts, replans, tier,
                                      failure_log)
            strategy = STRATEGIES[nxt]
            if nxt == 3:
                why = (f"the budget is still exceeded by S${validation['budget']['over_by']:.2f}" if not validation["budget"]["ok"]
                       else "no sufficiently varied dishes exist under the current limits")
                ok = self.human.confirm_relax(
                    f"{why}. May I relax the per-meal time limit by 5 minutes and allow "
                    f"the same dish up to {self.cfg.max_repeat + 1} times?")
                trace.emit("hitl", node_name="HITL-3", decision="yes" if ok else "no")
                if not ok:
                    failure_log.append({"code": "ESCALATED", "attempt": attempts})
                    return self._escalate(req, plan, shopping, validation, trace, llm, tools, attempts, replans, tier,
                                          failure_log)
                relaxed = True
            replans.append(strategy)
            failure_log.append({"code": FAILURE_CODE[nxt] if validation["budget"]["ok"] is False else "CONSTRAINT_VIOLATION", "attempt": attempts})
            trace.emit("replan", decision=strategy, attempt=attempts, reason=f"over_by={validation['budget']['over_by']} viol={len(validation['constraint_violations'])}")
            top = self.memory.top_reflection("BUDGET_OVER", tier) if nxt == 1 else None
            reflection = reflection_text(top)

        # ---- HITL-2
        summary = self._explain(req, plan, validation, llm)
        d2 = self.human.approve_plan(summary)
        trace.emit("hitl", node_name="HITL-2", decision=d2["decision"])
        if d2["decision"] == "reject" and attempts <= self.cfg.max_replans:
            self.memory.add_rejection(sorted({m["recipe_id"] for m in meals}), d2.get("note", ""))
            blacklist |= {m["recipe_id"] for m in meals}
            res = self._regenerate(req, blacklist, trace, llm, tools, recipe_agent, shop_agent, fewshot, attempts)
            if res:
                plan, shopping, validation, ctx = res
                summary = self._explain(req, plan, validation, llm)
                attempts += 1

        # ---- Learn: reflection only when a replan actually worked
        if replans:
            self.memory.add_reflection("BUDGET_OVER", f"budget_tier={tier}", replans[-1], tier)
            trace.emit("learn", decision="reflection_written", reason=replans[-1])
        self._offer_preferences(req, trace)
        return self._finish(req, plan, shopping, validation, summary, trace, llm, tools, attempts, replans, ctx)

    def _regenerate(self, req, blacklist, trace, llm, tools, recipe_agent, shop_agent, fewshot, attempts):
        tools.new_round()
        ctx = recipe_agent.context(req, None, blacklist)
        recipe_agent.retrieve(ctx)
        if not ctx.pool:
            return None
        meals, mode = recipe_agent.compose(ctx, fewshot, "", "the user rejected the last version - propose different dishes")
        shopping = shop_agent.price(meals, req["household_size"], req.get("assume_pantry", True))
        validation = shop_agent.validate(req, meals, shopping, ctx)
        if validation["allergen_confirmed"]:
            return None
        return {"meals": meals, "version": attempts + 1}, shopping, validation, ctx

    def _offer_preferences(self, req: dict, trace: Trace) -> None:
        """Only after an explicit yes does anything reach long-term memory (PRD 8.3)."""
        items = [{"kind": "allergy", "value": a["category"], "category": a["category"], "severity": a["severity"]}
                 for a in req["allergies"] if a.get("raw") != "saved preference"]
        if req.get("vegetarian"):
            items.append({"kind": "diet", "value": "vegetarian"})
        if not items:
            return
        desc = "、".join(f"{i['kind']}:{i['value']}" for i in items)
        if self.human.confirm_save_preference(desc):
            for it in items:
                self.memory.save_preference(it, "user_confirmed", confirmed=True)
            trace.emit("learn", decision="preference_saved", reason=desc[:40])

    # ------------------------------------------------------------------ escalation
    def _escalate(self, req, plan, shopping, validation, trace, llm, tools, attempts, replans, tier, failure_log):
        b = validation["budget"]
        cons = validation["constraint_violations"]
        need = round(b["total_pack_cost"] / (1 + self.cfg.budget_tolerance), 0)
        options = [f"raise the budget to about S${need:.0f} (the cheapest feasible plan costs S${b['total_pack_cost']:.2f})",
                   "reduce the number of people or days (e.g. 1-2 days fewer)",
                   "relax the limits: longer per-meal time, more repeats, or more vegetarian meals"]
        if b["ok"]:                                            # constraint (not budget) failure
            options = ["relax the per-meal cooking time limit",
                       "reduce days or meals per day to lower the variety requirement",
                       "relax the diet limit (e.g. allow a little meat) - allergen limits will not be relaxed"]
        summary = self._explain(req, plan, validation, llm, escalated=True)
        trace.emit("escalate", decision="3_options", attempt=attempts)
        self.memory.add_reflection("BUDGET_OVER", "all_strategies_failed", "none", tier)
        reply = (f"{summary}\n\n### Budget cannot be met\nTried {len(replans)} replanning strategies "
                 f"({' -> '.join(replans) or 'none'}), and"
                 f"{('still over by S$%.2f' % b['over_by']) if not b['ok'] else ('still cannot satisfy every constraint (' + ', '.join(cons[:3]) + ')')}."
                 " Below is the **closest** plan for you to decide on (it did not pass validation - do not use it as is):\n\n"
                 + self._body(req, plan, shopping, validation) + "\n\n### Your options\n"
                 + "\n".join(f"{i}. {o}" for i, o in enumerate(options, 1)))
        self.last = {"req": req, "plan": plan, "shopping": shopping, "validation": validation}
        return self._result("escalated", reply, trace, llm, tools, plan=plan, shopping=shopping,
                            validation=validation, requirements=req, options=options, attempts=attempts,
                            replans=replans)

    # ------------------------------------------------------------------ output
    def _explain(self, req, plan, validation, llm, escalated=False) -> str:
        b = validation["budget"]
        facts = {"people": req["household_size"], "days": req["planning_days"], "meals": len(plan["meals"]),
                 "total_pack_cost": b["total_pack_cost"], "budget": b["amount"], "within_budget": b["ok"],
                 "allergies_checked": bool(req["allergies"]), "assumptions": req["assumptions"]}
        template = (f"Planned {len(plan['meals'])} meals over {req['planning_days']} days for "
                    f"{req['household_size']} people; the basket costs about S${b['total_pack_cost']:.2f}"
                    + ((f", which is {'within' if b['ok'] else 'over'} the S${b['amount']:.0f} budget")
                       if b["amount"] else "")
                    + ". Prices are estimates on sample data.")
        try:
            out = llm.generate("explain", ExplainOut, prompts.EXPLAIN_SYSTEM, prompts.explain_user(facts),
                               {"template": template})
            text = out.summary
            # the narrative must not contradict the computed total: if it quotes numbers, fall back to the template
            import re
            nums = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)}
            allowed = {float(req["household_size"]), float(req["planning_days"]), float(len(plan["meals"])),
                       round(b["total_pack_cost"], 2), round(b["total_pack_cost"], 1), round(b["total_pack_cost"]),
                       float(b["amount"] or 0), 5.0, 2.0, 1.0, 3.0}
            if any(n not in allowed and n > 9 for n in nums):
                return template
            return text
        except AgentError:
            return template

    def _body(self, req, plan, shopping, validation) -> str:
        return (f"### Weekly plan\n{render.render_plan(self.store, plan, req['planning_days'])}\n\n"
                f"### Shopping list (by supermarket zone)\n{render.render_shopping(self.store, shopping)}\n\n"
                f"### Validation report\n{render.render_validation(validation, req)}")

    def _finish(self, req, plan, shopping, validation, summary, trace, llm, tools, attempts, replans, ctx) -> Result:
        issues = gr.cp4_check(self.store, req, plan, shopping, validation, summary)
        trace.emit("cp4", guardrail_hit=issues[0]["rule"] if issues else None, decision="blocked" if issues else "pass")
        if issues:
            return self._result("failed", "Final check failed (" + issues[0]["rule"] + "); for safety the plan is withheld.",
                                trace, llm, tools, requirements=req, attempts=attempts, guardrail="cp4")
        note = (f"\n\n> Met the budget after {len(replans)} replanning round(s) ({' -> '.join(replans)})."
                if replans else "")
        assume = ("\n\n> Assumptions: " + "; ".join(req["assumptions"])) if req["assumptions"] else ""
        reply = f"{summary}{note}{assume}\n\n" + self._body(req, plan, shopping, validation)
        self.last = {"req": req, "plan": plan, "shopping": shopping, "validation": validation}
        return self._result("done", reply, trace, llm, tools, plan=plan, shopping=shopping, validation=validation,
                            requirements=req, attempts=attempts, replans=replans)

    # ------------------------------------------------------------------ query / modify
    def _query(self, parsed, trace, llm, tools) -> Result:
        if not self.last:
            return self._result("needs_input", "No plan yet. Tell me the headcount, budget and foods to avoid and I will plan the week.", trace, llm, tools)
        L = self.last
        if parsed.target_day:
            ms = [m for m in L["plan"]["meals"] if m["day"] == parsed.target_day]
            txt = "; ".join(f"{render.SLOT_LABEL.get(m['slot'], m['slot'])}: {self.store.recipe_name(m['recipe_id'])}"
                      for m in ms) or "nothing planned for that day"
            return self._result("done", f"{render.day_label(parsed.target_day, L['req']['planning_days'])}：{txt}",
                                trace, llm, tools, plan=L["plan"])
        b = L["validation"]["budget"]
        return self._result("done", f"The current plan costs S${b['total_pack_cost']:.2f} as a basket "
                                  f"(S${b['total_consumption_cost']:.2f} actually consumed).\n\n"
                            + self._body(L["req"], L["plan"], L["shopping"], L["validation"]), trace, llm, tools,
                            plan=L["plan"], shopping=L["shopping"], validation=L["validation"])

    def _modify(self, parsed, trace, llm, tools) -> Result:
        if not self.last:
            return self._result("needs_input", "There is no plan to modify yet - let me generate one first.", trace, llm, tools)
        from .contracts import ComposeOut as _C
        L = self.last
        req, plan = L["req"], L["plan"]
        meals = [dict(m) for m in plan["meals"]]
        day = parsed.target_day
        cand_idx = [i for i, m in enumerate(meals) if m["day"] == day and (not parsed.target_slot or m["slot"] == parsed.target_slot)]
        if not cand_idx:
            return self._result("needs_input", "I could not tell which meal to swap - say which day and lunch or dinner.", trace, llm, tools)
        idx = cand_idx[-1]                                     # default: dinner
        recipe_agent = RecipeAgent(self.store, self.cfg, llm, tools, self.memory, trace)
        shop_agent = ShoppingAgent(self.store, self.cfg, tools, trace)
        vctx = recipe_agent.context(req)                       # clean context for validation
        ctx = recipe_agent.context(req)                        # search context: don't re-pick what is already planned
        ctx.blacklist |= {m["recipe_id"] for m in meals}
        recipe_agent.retrieve(ctx, {"queries": [parsed.replace_hint or "home-style dish"]})
        options = []
        before_total = L["validation"]["budget"]["total_pack_cost"]
        counts = {}
        for m in meals:
            counts[m["recipe_id"]] = counts.get(m["recipe_id"], 0) + 1
        for c in ctx.pool[:8]:
            rid = c["recipe_id"]
            trial = [dict(m) for m in meals]
            trial[idx] = {**trial[idx], "recipe_id": rid}
            from .planner import violations
            if any(v["idx"] == idx or v["idx"] is None for v in violations(trial, vctx)):
                continue
            sh = shop_agent.price(trial, req["household_size"], req.get("assume_pantry", True))
            ok = not req.get("budget_amount") or sh["total_pack_cost"] <= req["budget_amount"] * (1 + self.cfg.budget_tolerance)
            if ok:
                options.append((c, trial, sh))
            if len(options) >= 3:
                break
        if not options:
            return self._result("needs_input", "No suitable replacement within the budget and constraints - try other wording or a higher budget?",
                                trace, llm, tools, plan=plan)
        ids = [o[0]["recipe_id"] for o in options]
        try:
            pick = llm.generate("partial", _C, prompts.COMPOSE_SYSTEM,
                                prompts.partial_user(meals[idx], [o[0] for o in options], self.store, parsed.replace_hint or ""),
                                {"partial_choice": [{"day": meals[idx]["day"], "slot": meals[idx]["slot"],
                                                     "recipe_id": ids[0], "reason": "best match for the swap within budget"}]},
                                validator=lambda o: (_ for _ in ()).throw(ValueError("bad id")) if o.meals[0].recipe_id not in ids else None)
            chosen = pick.meals[0].recipe_id
        except AgentError:
            chosen = ids[0]
        c, trial, sh = next(o for o in options if o[0]["recipe_id"] == chosen)
        val = shop_agent.validate(req, trial, sh, vctx)
        diff = {"changed": [{"day": meals[idx]["day"], "slot": meals[idx]["slot"], "before": meals[idx]["recipe_id"],
                             "after": chosen}], "total_before": before_total, "total_after": sh["total_pack_cost"]}
        new_plan = {"meals": trial, "version": plan["version"] + 1}
        trace.emit("partial_replan", decision=chosen, reason=f"{len(trial) - 1} meals untouched")
        self.last = {"req": req, "plan": new_plan, "shopping": sh, "validation": val}
        reply = "Swapped. The other meals are unchanged:\n\n" + render.render_diff(self.store, diff, req["planning_days"]) + \
                "\n\n### Validation after the swap\n" + render.render_validation(val, req)
        return self._result("done", reply, trace, llm, tools, plan=new_plan, shopping=sh, validation=val,
                            requirements=req, diff=diff)
