"""Release stage: Regression & Reporting (agent 4 in the reference design) and the Release Gate."""
from __future__ import annotations

from collections import Counter
from datetime import date

from .. import connectors
from .base import Agent, AgentResult, Artifact, Finding
from .defects import DefectIntelligence


class RegressionReporting(Agent):
    id = "regression_reporting"
    name = "Regression & Reporting"
    stage = "release"
    color = "green"
    summary = ("Ranks regression tests by defect history and builds the weekly digest and the QBR pack. "
               "Reports measure work, areas and pods — never individuals.")
    reads = ["Test cases", "Test results", "Defect risk scores", "All agents' metrics"]
    produces = "QBR · digest · regression pack"
    audience = "QA Manager"
    builds_on = ["ADO-LLM-defect-analyzer (trend narrative, Power BI export)"]

    def run(self, ctx) -> AgentResult:
        res = AgentResult()
        snap = ctx.snapshot
        scorer = DefectIntelligence()
        risk = {s["id"]: scorer.score(ctx, s)[0] for s in snap["stories"]}
        fails = Counter(r["test_case_id"] for run in snap["test_runs"] for r in run["results"] if r["outcome"] == "Failed")
        ranked = sorted(snap["test_cases"],
                        key=lambda t: -(risk.get(t["story_id"], 0) + fails[t["id"]] * 4 + (3 - t["priority"]) * 2))
        lines = ["rank,test_id,title,area,priority,automated,story_risk,past_failures"]
        for i, t in enumerate(ranked, 1):
            title = t["title"].replace('"', "'")
            lines.append(f'{i},{t["id"]},"{title}",{t["area"]},{t["priority"]},{t["automated"]},'
                         f'{risk.get(t["story_id"], 0)},{fails[t["id"]]}')
        res.artifacts.append(Artifact("csv", "regression-pack.csv", "\n".join(lines) + "\n"))
        cut = max(1, len(ranked) // 3)
        res.metrics = {"regression_tests_ranked": len(ranked), "smoke_cut": cut,
                       "smoke_pack": [t["id"] for t in ranked[:cut]]}

        digest = self.digest(ctx)
        qbr = self.qbr(ctx)
        res.artifacts += [Artifact("markdown", "weekly-digest.md", digest), Artifact("markdown", "qbr-pack.md", qbr)]
        week = date.fromisoformat(snap["as_of"]).isocalendar()
        res.findings.append(Finding(
            self.id, f"digest:{week[0]}-W{week[1]:02d}", f"Weekly QA digest ready (week {week[1]})",
            "The digest summarises readiness, coverage, execution, defects and release risk for this week.",
            "low", "QA Manager", f"{week[0]}-W{week[1]:02d}",
            "Approve to send the digest to the QA management list.", {"artifact": "weekly-digest.md"}))
        return res

    @staticmethod
    def _m(ctx, agent_id: str) -> dict:
        r = ctx.outputs.get(agent_id)
        return r.metrics if r else {}

    def digest(self, ctx) -> str:
        snap = ctx.snapshot
        req, td, dr = self._m(ctx, "requirement_reviewer"), self._m(ctx, "test_designer"), self._m(ctx, "delivery_risk")
        ex, di, au = self._m(ctx, "execution_analyst"), self._m(ctx, "defect_intelligence"), self._m(ctx, "automation_engineer")
        out = [f"# QA Sentinel weekly digest — {snap['project']}", f"_As of {snap['as_of']} · source: {snap['source']}_", "",
               "## Headlines",
               f"- Sprint **{dr.get('sprint', '—')}**: {dr.get('done_points', 0)}/{dr.get('scope_points', 0)} points done, "
               f"gap to ideal {dr.get('gap_points', 0)}, {dr.get('days_left', '—')} day(s) left.",
               f"- Requirement readiness: {pct(req.get('readiness_rate'))} of open stories are ready to test.",
               f"- Requirement coverage: {pct(td.get('requirement_coverage'))} of in-flight stories have tests.",
               f"- Sprint pass rate: {pct(ex.get('sprint_pass_rate'))} over {ex.get('executed', 0)} executions; "
               f"{ex.get('flaky_tests', 0)} flaky test(s).",
               f"- Defect leakage (UAT + Prod): {pct(di.get('overall_leakage'))}.",
               f"- Automation rate: {pct(au.get('automation_rate'))}.", "",
               "## Highest-risk stories", "| Story | Area | Risk | Bugs |", "|---|---|---|---|"]
        for r in di.get("top_risk", []):
            out.append(f"| #{r['id']} {r['title']} | {r['area']} | {r['score']} | {r['bugs']} |")
        out += ["", "## Leakage by area", "| Area | Bugs | UAT | Prod | Leakage |", "|---|---|---|---|---|"]
        for a, v in sorted(di.get("leakage_by_area", {}).items()):
            out.append(f"| {a} | {v['total']} | {v['uat']} | {v['prod']} | {pct(v['leakage'])} |")
        out += ["", "_Measures work, areas and pods only. No individual is scored._", ""]
        return "\n".join(out)

    def qbr(self, ctx) -> str:
        snap = ctx.snapshot
        di, td, au = self._m(ctx, "defect_intelligence"), self._m(ctx, "test_designer"), self._m(ctx, "automation_engineer")
        sev = Counter(b["severity"] for b in snap["bugs"])
        return "\n".join([
            f"# Quarterly business review pack — {snap['project']}", "",
            "## Quality outcomes",
            f"- Bugs logged: {len(snap['bugs'])} (sev1 {sev.get(1, 0)}, sev2 {sev.get(2, 0)}, sev3 {sev.get(3, 0)}, sev4 {sev.get(4, 0)})",
            f"- Escapes to UAT/Prod: {pct(di.get('overall_leakage'))} of all bugs",
            f"- Root-cause mix: " + ", ".join(f"{k} {v}" for k, v in sorted(di.get('rca_mix', {}).items())),
            "", "## Coverage and automation",
            f"- Requirement coverage: {pct(td.get('requirement_coverage'))}",
            f"- Automation rate: {pct(au.get('automation_rate'))} ({au.get('automated', 0)} automated, {au.get('manual', 0)} manual)",
            "", "## Governance",
            "- Azure DevOps access is read-only; the portal never writes back.",
            "- Every finding was approved by a QA lead before anyone was mailed; the audit log is append-only.",
            "- Reports measure work, not people.", ""])


class ReleaseGate(Agent):
    id = "release_gate"
    name = "Release Readiness Gate"
    stage = "release"
    color = "green"
    summary = ("Turns every agent's evidence into a go / no-go recommendation against the team's thresholds: "
               "open sev 1–2 bugs, pass rate, leakage and coverage. For GenAI features, adds the LLM Eval "
               "Platform's quality gate. The Release Manager decides.")
    reads = ["Agent metrics", "Open bugs", "Thresholds (qa_rules.json)"]
    produces = "go / no-go recommendation"
    audience = "Release Manager"
    builds_on = ["llm-eval-platform (CI quality gate for GenAI apps)"]
    connector = "llm_eval_platform"

    def run(self, ctx) -> AgentResult:
        res = AgentResult()
        snap, t = ctx.snapshot, ctx.rules["release_gate"]
        open_bugs = [b for b in snap["bugs"] if b["state"] != "Closed"]
        ex = ctx.outputs.get("execution_analyst")
        di = ctx.outputs.get("defect_intelligence")
        td = ctx.outputs.get("test_designer")
        pass_rate = ex.metrics.get("sprint_pass_rate") if ex else None
        leakage = di.metrics.get("overall_leakage") if di else None
        coverage = td.metrics.get("requirement_coverage") if td else None
        checks = [
            ("Open sev 1 bugs", sum(b["severity"] == 1 for b in open_bugs), f"≤ {t['max_open_sev1']}",
             lambda v: v <= t["max_open_sev1"]),
            ("Open sev 2 bugs", sum(b["severity"] == 2 for b in open_bugs), f"≤ {t['max_open_sev2']}",
             lambda v: v <= t["max_open_sev2"]),
            ("Sprint pass rate", pass_rate, f"≥ {pct(t['min_pass_rate'])}", lambda v: v is not None and v >= t["min_pass_rate"]),
            ("Defect leakage", leakage, f"≤ {pct(t['max_leakage'])}", lambda v: v is not None and v <= t["max_leakage"]),
            ("Requirement coverage", coverage, f"≥ {pct(t['min_requirement_coverage'])}",
             lambda v: v is not None and v >= t["min_requirement_coverage"]),
        ]
        gate = [{"check": n, "value": v, "threshold": th, "pass": bool(f(v))} for n, v, th, f in checks]
        url = ctx.settings.tools.get("llm_eval_platform", "")
        if url:
            ev = connectors.get_json(url, "/health")
            gate.append({"check": "GenAI quality gate (LLM Eval Platform)", "value": "online" if ev else "unreachable",
                         "threshold": "reachable", "pass": ev is not None})
            res.mode = "connected" if ev else res.mode
        failed = [g for g in gate if not g["pass"]]
        verdict = "GO" if not failed else "NO-GO"
        rel = (snap.get("releases") or [{"id": "current", "name": "Current release"}])[0]
        res.metrics = {"verdict": verdict, "gate": gate, "release": rel["name"]}
        res.findings.append(Finding(
            self.id, f"gate:{rel['id']}:{verdict}:{len(failed)}",
            f"{rel['name']}: recommendation {verdict}" + (f" — {len(failed)} check(s) failing" if failed else ""),
            "; ".join(f"{g['check']} = {fmt(g['value'])} (needs {g['threshold']})" for g in failed) or "All release checks pass.",
            "high" if failed else "low", "Release Manager", rel["name"],
            "Recommendation only. The Release Manager records the go / no-go decision.", {"gate": gate}))
        return res


def pct(v) -> str:
    return "—" if v is None else f"{round(v * 100)}%"


def fmt(v) -> str:
    return pct(v) if isinstance(v, float) else str(v)
