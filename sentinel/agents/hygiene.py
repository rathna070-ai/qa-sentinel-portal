"""Design stage: Hygiene Reviewer (agent 1 in the reference design)."""
from __future__ import annotations

from .base import Agent, AgentResult, Finding


class HygieneReviewer(Agent):
    id = "hygiene_reviewer"
    name = "Hygiene Reviewer"
    stage = "design"
    color = "blue"
    summary = ("Checks work items against the team's QA rules and flags test runs with no evidence: bugs "
               "without repro steps, stories resolved with no tests, stories closed over open bugs.")
    reads = ["Work items", "Bugs", "Test runs"]
    produces = "findings"
    audience = "QA Lead"
    builds_on = ["SprintGuard ADO reviewer (reference design)"]

    def run(self, ctx) -> AgentResult:
        r = ctx.rules["hygiene"]
        res = AgentResult()
        snap = ctx.snapshot
        if r["require_repro_steps_on_bugs"]:
            for b in snap["bugs"]:
                if b["state"] != "Closed" and len((b.get("repro_steps") or "").strip()) < 10:
                    res.findings.append(Finding(
                        self.id, f"no-repro:{b['id']}", f"Bug #{b['id']} has no repro steps",
                        f"'{b['title']}' ({b['area']}, sev {b['severity']}) cannot be retested reliably.",
                        "medium", "QA Tester", f"#{b['id']}",
                        "Add numbered steps, test data and the environment it was found in."))
        if r["require_tests_before_resolve"]:
            for s in snap["stories"]:
                if s["state"] in ("Resolved", "Closed") and not ctx.tests_for(s["id"]):
                    res.findings.append(Finding(
                        self.id, f"resolved-untested:{s['id']}", f"Story #{s['id']} {s['state'].lower()} without tests",
                        f"'{s['title']}' moved to {s['state']} with no linked test case.",
                        "high", "QA Lead", f"#{s['id']}", "Link or write test cases before the story is accepted."))
        if r["block_close_with_open_bugs"]:
            for s in snap["stories"]:
                open_bugs = [b["id"] for b in ctx.bugs_for(s["id"]) if b["state"] != "Closed"]
                if s["state"] == "Closed" and open_bugs:
                    res.findings.append(Finding(
                        self.id, f"closed-open-bugs:{s['id']}", f"Story #{s['id']} closed with {len(open_bugs)} open bug(s)",
                        f"'{s['title']}' is Closed but bugs {', '.join('#' + str(i) for i in open_bugs)} are still open.",
                        "high", "QA Lead", f"#{s['id']}", "Reopen the story or defer the bugs with a recorded decision.",
                        {"open_bugs": open_bugs}))
        if r["require_evidence_on_failed_runs"]:
            for run in snap["test_runs"]:
                if run["failed"] and not run["has_attachments"]:
                    res.findings.append(Finding(
                        self.id, f"no-evidence:{run['id']}", f"Run {run['id']} has failures but no evidence",
                        f"'{run['name']}' failed {run['failed']} test(s) with no screenshot, log or attachment.",
                        "medium", "QA Tester", f"run {run['id']}", "Attach screenshots or logs to each failed result."))
        res.metrics = {"rules_checked": sum(1 for v in r.values() if v), "violations": len(res.findings)}
        return res
