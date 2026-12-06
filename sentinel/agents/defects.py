"""Analyze stage: Defect Intelligence (agent 3 in the reference design)."""
from __future__ import annotations

from collections import Counter, defaultdict

from .. import connectors
from .base import Agent, AgentResult, Finding


class DefectIntelligence(Agent):
    id = "defect_intelligence"
    name = "Defect Intelligence"
    stage = "analyze"
    color = "red"
    summary = ("Scores each story's defect risk from its bugs, PR churn and comments; tracks leakage to UAT "
               "and production by area; reads root-cause trends from DefectDNA when it is running.")
    reads = ["Bugs", "Pull requests", "Work item comments", "RCA field"]
    produces = "risk score · leakage · RCA mix"
    audience = "QA Manager"
    builds_on = ["DefectDNA (AI RCA + RAG + trends)", "ADO-LLM-defect-analyzer", "AI_Defect_Triage"]
    connector = "defectdna"

    def score(self, ctx, story: dict) -> tuple[float, dict]:
        r = ctx.rules["defects"]
        bugs = ctx.bugs_for(story["id"])
        sev = sum(r["severity_weight"].get(str(b["severity"]), 1) for b in bugs)
        reopen = sum(b.get("reopened", 0) for b in bugs) * r["reopen_weight"]
        churn = story.get("pr_count", 0) * r["pr_weight"] + (2 if story.get("files_changed", 0) > r["churn_files_threshold"] else 0)
        text = " ".join(story.get("comments", []) + [c for b in bugs for c in b.get("comments", [])]).lower()
        kw = sum(text.count(k) for k in r["comment_keywords"]) * 2
        total = round(sev + reopen + churn + kw, 1)
        return total, {"severity": sev, "reopens": reopen, "churn": round(churn, 1), "comment_signals": kw, "bugs": len(bugs)}

    def run(self, ctx) -> AgentResult:
        res = AgentResult()
        snap = ctx.snapshot
        threshold = ctx.rules["defects"]["high_risk_score"]
        scored = [(s, *self.score(ctx, s)) for s in snap["stories"]]
        # Flag stories over the threshold, but at most the riskiest 10% (min 3), so a defect-heavy
        # project yields a short list to act on rather than every story.
        cap = max(3, len(scored) // 10)
        flagged = {s["id"] for s, total, _ in sorted(scored, key=lambda x: -x[1])[:cap] if total >= threshold}
        scores = []
        for s, total, parts in scored:
            scores.append({"id": s["id"], "title": s["title"], "area": s["area"], "score": total, **parts})
            if s["id"] in flagged:
                res.findings.append(Finding(
                    self.id, f"risk:{s['id']}", f"#{s['id']} {s['title']}: defect risk {total}",
                    f"Severity {parts['severity']}, reopens {parts['reopens']}, PR churn {parts['churn']}, "
                    f"comment signals {parts['comment_signals']} across {parts['bugs']} bug(s).",
                    "high" if total >= threshold * 1.5 else "medium", "QA Manager", f"#{s['id']}",
                    "Add this story's tests to the regression pack and plan a focused retest.", parts))
        scores.sort(key=lambda x: -x["score"])

        area = defaultdict(Counter)
        for b in snap["bugs"]:
            area[b["area"]][b["found_in"] or "unknown"] += 1
        leakage = {}
        for a, c in area.items():
            total = sum(c.values())
            leaked = c.get("UAT", 0) + c.get("Prod", 0)
            leakage[a] = {"total": total, "uat": c.get("UAT", 0), "prod": c.get("Prod", 0),
                          "leakage": round(leaked / total, 2) if total else 0}
            if c.get("Prod", 0) >= 2:
                res.findings.append(Finding(
                    self.id, f"leakage:{a}", f"{a}: {c['Prod']} production escapes",
                    f"{leaked} of {total} {a} bugs were found after QA (UAT {c.get('UAT', 0)}, Prod {c['Prod']}).",
                    "high", "QA Manager", a, "Run a leakage review: which test layer should have caught each escape?",
                    leakage[a]))
        all_bugs = len(snap["bugs"])
        leaked_all = sum(1 for b in snap["bugs"] if b["found_in"] in ("UAT", "Prod"))
        res.metrics = {"top_risk": scores[:5], "leakage_by_area": leakage,
                       "overall_leakage": round(leaked_all / all_bugs, 2) if all_bugs else 0,
                       "rca_mix": dict(Counter(b["rca"] for b in snap["bugs"] if b.get("rca")))}

        trends = connectors.get_json(ctx.settings.tools.get("defectdna", ""), "/health/ready")
        if trends is not None:
            res.mode = "connected"
            res.metrics["defectdna"] = "online — open DefectDNA for AI RCA review"
        return res
