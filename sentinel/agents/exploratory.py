"""Automate stage: Exploratory Scout. Charters for where scripted tests are thin and defects cluster."""
from __future__ import annotations

from collections import defaultdict

from .. import connectors
from .base import Agent, AgentResult, Finding


class ExploratoryScout(Agent):
    id = "exploratory_scout"
    name = "Exploratory Scout"
    stage = "automate"
    color = "teal"
    summary = ("Writes exploratory charters for areas where defects cluster and scripted coverage is thin. "
               "When the Exploratory Testing Agent is running, pulls its open findings in for review.")
    reads = ["Bugs by area", "Test cases by area", "Exploratory agent findings"]
    produces = "charters · exploratory findings"
    audience = "QA Tester"
    builds_on = ["-exploratory-testing-agent (MCP + RAG over MongoDB)"]
    connector = "exploratory_agent"

    def run(self, ctx) -> AgentResult:
        res = AgentResult()
        snap = ctx.snapshot
        area = defaultdict(lambda: {"bugs": 0, "sev12": 0, "prod": 0, "tests": 0, "titles": []})
        for b in snap["bugs"]:
            a = area[b["area"]]
            a["bugs"] += 1
            a["sev12"] += b["severity"] <= 2
            a["prod"] += b["found_in"] == "Prod"
            a["titles"].append(b["title"])
        for t in snap["test_cases"]:
            area[t["area"]]["tests"] += 1
        ranked = sorted(area.items(), key=lambda kv: -(kv[1]["sev12"] * 3 + kv[1]["prod"] * 4 - kv[1]["tests"] * 0.5))
        for name, a in ranked[:3]:
            res.findings.append(Finding(
                self.id, f"charter:{name}", f"Charter: explore {name} for failure modes like past escapes",
                f"{a['bugs']} bugs ({a['sev12']} sev 1–2, {a['prod']} found in production) against {a['tests']} "
                f"scripted tests. Recent examples: {'; '.join(a['titles'][:3])}.",
                "medium", "QA Tester", name,
                f"60-minute session: explore {name} with concurrency, timeouts, retries and boundary data; "
                "log anything reproducible as a finding.", {"bugs": a["bugs"], "tests": a["tests"]}))
        res.metrics = {"areas_ranked": len(ranked)}

        found = connectors.get_json(ctx.settings.tools.get("exploratory_agent", ""), "/api/findings")
        if isinstance(found, list):
            res.mode = "connected"
            for f in found[:20]:
                fid = f.get("_id") or f.get("id")
                res.findings.append(Finding(
                    self.id, f"eta:{fid}", f"Exploratory agent: {f.get('title', 'finding')}",
                    f.get("description", ""), "medium", "QA Tester", str(f.get("url", "")),
                    "Verify the repro in the agent console, then promote it to a regression test."))
            res.metrics["exploratory_agent_findings"] = len(found)
        return res
