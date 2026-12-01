"""External memory (PRD 8.2 / 8.3).

Two classes with different write permissions (decision D7):
  * user preferences  -> only written after the user confirmed (NEEDS_CONFIRMATION otherwise)
  * system run logs   -> rejections.jsonl / reflection_log.jsonl, auto-written, no personal data
"""
from __future__ import annotations

import json
import pathlib
import time

from .errors import AgentError


class Memory:
    def __init__(self, directory: pathlib.Path):
        self.dir = pathlib.Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pref_path = self.dir / "preferences.jsonl"
        self.rej_path = self.dir / "rejections.jsonl"
        self.refl_path = self.dir / "reflection_log.jsonl"

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _read(path: pathlib.Path) -> list[dict]:
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out

    @staticmethod
    def _append(path: pathlib.Path, row: dict) -> None:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ----------------------------------------------------------------- preferences (confirmed only)
    def save_preference(self, pref: dict, source: str, confirmed: bool = False) -> dict:
        if not confirmed:
            raise AgentError("NEEDS_CONFIRMATION", "preferences are only written after the user confirms")
        allowed = {"kind", "value", "category", "severity"}          # diet-related fields only, no PII
        row = {k: v for k, v in pref.items() if k in allowed}
        row.update(source=source, ts=int(time.time()))
        existing = self.load_preferences()
        if any(all(e.get(k) == row.get(k) for k in ("kind", "value", "category", "severity")) for e in existing):
            return {"ok": True, "duplicate": True}
        self._append(self.pref_path, row)
        return {"ok": True}

    def load_preferences(self) -> list[dict]:
        return self._read(self.pref_path)

    # ----------------------------------------------------------------- rejections (system log)
    def add_rejection(self, recipe_ids: list[str], reason: str) -> None:
        self._append(self.rej_path, {"recipe_ids": recipe_ids, "reason": reason, "ts": int(time.time())})

    def rejected_recipe_ids(self) -> set[str]:
        out: set[str] = set()
        for r in self._read(self.rej_path):
            out.update(r.get("recipe_ids", []))
        return out

    # ----------------------------------------------------------------- reflection (system log)
    def add_reflection(self, failure_type: str, trigger: str, effective_strategy: str, budget_tier: str) -> None:
        self._append(self.refl_path, {"failure_type": failure_type, "trigger": trigger,
                                       "effective_strategy": effective_strategy,
                                       "budget_tier": budget_tier, "ts": int(time.time())})

    def top_reflection(self, failure_type: str, budget_tier: str) -> dict | None:
        """top-1 entry with a working strategy; same budget tier preferred, newest first."""
        rows = [r for r in self._read(self.refl_path)
                if r.get("failure_type") == failure_type and r.get("effective_strategy") not in (None, "none")]
        rows.sort(key=lambda r: (r.get("budget_tier") == budget_tier, r.get("ts", 0)), reverse=True)
        return rows[0] if rows else None

    # ----------------------------------------------------------------- user-facing commands
    def show(self) -> str:
        prefs, rej, refl = self.load_preferences(), self._read(self.rej_path), self._read(self.refl_path)
        lines = ["**What I remember** (food-related only, stored on this machine)"]
        lines += [f"- Preference: {p.get('kind')}={p.get('value')}"
                  + (f" ({p.get('severity')})" if p.get("severity") else "") for p in prefs] or ["- Preference: none"]
        lines.append(f"- Rejected plans: {len(rej)}; reflections: {len(refl)}")
        return "\n".join(lines)

    def forget(self) -> None:
        for p in (self.pref_path, self.rej_path, self.refl_path):
            if p.exists():
                p.unlink()
