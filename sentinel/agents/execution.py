"""Execute stage: Execution Analyst. Pass rates, untriaged failures and flaky tests."""
from __future__ import annotations

from collections import defaultdict

from .. import connectors
from .base import Agent, AgentResult, Finding


class ExecutionAnalyst(Agent):
    id = "execution_analyst"
    name = "Execution Analyst"
    stage = "execute"
    color = "cyan"
    summary = ("Reads test runs: pass rate by area for the current sprint, failures nobody has raised a bug "
               "for, and tests that flip between pass and fail. Pulls the Web Test Toolkit's latest automated run.")
    reads = ["Test runs", "Test results", "Bugs"]
    produces = "pass rate · untriaged failures · flaky tests"
    audience = "QA Tester"
    builds_on = ["WebTestToolkit execution + LLM failure analysis"]
    connector = "web_test_toolkit"

    def run(self, ctx) -> AgentResult:
        res = AgentResult()
        snap = ctx.snapshot
        cur = snap.get("current_iteration")
        history = defaultdict(list)          # test id -> outcomes, oldest first
        for run in sorted(snap["test_runs"], key=lambda r: r["completed"]):
            for r in run["results"]:
                history[r["test_case_id"]].append(r["outcome"])
        tc = {t["id"]: t for t in snap["test_cases"]}
        open_bug_stories = {b["story_id"] for b in snap["bugs"] if b["state"] != "Closed"}

        by_area, latest_failed = {}, []
        for run in snap["test_runs"]:
            if run["iteration"] != cur:
                continue
            a = by_area.setdefault(run["area"] or run["name"], {"passed": 0, "failed": 0})
            a["passed"] += run["passed"]
            a["failed"] += run["failed"]
            latest_failed += [r["test_case_id"] for r in run["results"] if r["outcome"] == "Failed"]
        executed = sum(a["passed"] + a["failed"] for a in by_area.values())
        passed = sum(a["passed"] for a in by_area.values())
        res.metrics = {"sprint_pass_rate": round(passed / executed, 3) if executed else None,
                       "executed": executed, "by_area": by_area}

        for tid in latest_failed:
            t = tc.get(tid)
            if t and t["story_id"] not in open_bug_stories:
                res.findings.append(Finding(
                    self.id, f"untriaged:{tid}:{cur}", f"Test #{tid} failed with no open bug",
                    f"'{t['title']}' failed in the current sprint run and its story has no open bug.",
                    "high" if t["priority"] == 1 else "medium", "QA Tester", f"#{tid}",
                    "Triage: raise a bug with evidence, or mark the result as a test or environment issue."))
        flaky = [tid for tid, h in history.items() if len(h) >= 3 and "Failed" in h and h[-1] == "Passed"
                 and sum(1 for a, b in zip(h, h[1:]) if a != b) >= 2]
        for tid in flaky:
            t = tc.get(tid, {"title": f"test {tid}"})
            res.findings.append(Finding(
                self.id, f"flaky:{tid}", f"Test #{tid} looks flaky", f"'{t['title']}' outcomes: {' → '.join(history[tid])}.",
                "low", "QA Tester", f"#{tid}", "Quarantine and fix data or waits; a flaky test hides real regressions."))
        res.metrics["flaky_tests"] = len(flaky)

        latest = connectors.get_json(ctx.settings.tools.get("web_test_toolkit", ""), "/api/execution/runs/latest")
        if isinstance(latest, dict):
            res.mode = "connected"
            res.metrics["toolkit_latest_run"] = {k: latest.get(k) for k in ("id", "status", "passed", "failed") if k in latest}
        return res
