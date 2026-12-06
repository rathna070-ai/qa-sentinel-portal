"""Runs the sub-agents in lifecycle order and records everything a reviewer needs."""
from __future__ import annotations

import json
import time
import traceback

from . import demo_data
from .ado import AdoClient
from .agents import REGISTRY, AgentResult, RunContext
from .config import Settings, load_rules
from .db import Database, now
from .llm import LLM
from .review import upsert_findings


def load_snapshot(settings: Settings) -> dict:
    if settings.data_source == "ado":
        return AdoClient(settings.ado_org, settings.ado_project, settings.ado_pat, settings.ado_team).snapshot()
    return demo_data.build_snapshot()


class Orchestrator:
    def __init__(self, settings: Settings, db: Database, llm: LLM | None = None):
        self.settings, self.db = settings, db
        self.llm = llm or LLM(settings)
        self._snapshot = None

    def snapshot(self, refresh: bool = False) -> dict:
        if self._snapshot is None or refresh:
            self._snapshot = load_snapshot(self.settings)
        return self._snapshot

    def context(self, refresh: bool = False) -> RunContext:
        return RunContext(self.snapshot(refresh), load_rules(), self.llm, self.settings, self.db)

    def run(self, only: list[str] | None = None, trigger: str = "manual") -> dict:
        """Every agent computes (downstream agents need upstream metrics); findings from `only` are stored."""
        ctx = self.context(refresh=True)
        run_id = self.db.execute("INSERT INTO runs(started_at, source, trigger) VALUES (?,?,?)",
                                 (now(), ctx.snapshot["source"], trigger))
        selected = set(only or [a.id for a in REGISTRY])
        findings, summary = [], {}
        for agent in REGISTRY:
            t0 = time.perf_counter()
            try:
                result = agent.run(ctx)
                status, error = "ok", None
            except Exception as exc:  # one failing agent must not stop the others
                result, status, error = AgentResult(), "error", f"{type(exc).__name__}: {exc}"
                traceback.print_exc()
            ctx.outputs[agent.id] = result
            ms = int((time.perf_counter() - t0) * 1000)
            if agent.id not in selected:
                continue
            findings += result.findings
            self.db.execute(
                "INSERT INTO agent_runs(run_id,agent_id,status,mode,metrics_json,error,duration_ms) VALUES (?,?,?,?,?,?,?)",
                (run_id, agent.id, status, result.mode, json.dumps(result.metrics, default=str), error, ms))
            for art in result.artifacts:
                self.db.execute("INSERT INTO artifacts(run_id,agent_id,kind,name,content,created_at) VALUES (?,?,?,?,?,?)",
                                (run_id, agent.id, art.kind, art.name, art.content, now()))
            summary[agent.id] = {"status": status, "findings": len(result.findings), "mode": result.mode}
        ok_agents = {a for a, s in summary.items() if s["status"] == "ok"}
        stats = upsert_findings(self.db, run_id, ok_agents, findings)
        summary["_reconcile"] = stats
        self.db.execute("UPDATE runs SET finished_at=?, summary_json=? WHERE id=?", (now(), json.dumps(summary), run_id))
        self.db.audit("system", "run", None, {"run": run_id, "agents": sorted(selected), **stats})
        return {"run_id": run_id, "summary": summary}

    def latest_metrics(self) -> dict:
        rows = self.db.query(
            "SELECT ar.agent_id, ar.metrics_json, ar.mode, ar.status, ar.run_id FROM agent_runs ar "
            "JOIN (SELECT agent_id, MAX(id) mid FROM agent_runs GROUP BY agent_id) m ON ar.id = m.mid")
        return {r["agent_id"]: {**r, "metrics": json.loads(r["metrics_json"] or "{}")} for r in rows}

    def latest_artifacts(self, agent_id: str | None = None) -> list[dict]:
        sql = ("SELECT a.* FROM artifacts a JOIN (SELECT agent_id, MAX(run_id) r FROM artifacts GROUP BY agent_id) m "
               "ON a.agent_id = m.agent_id AND a.run_id = m.r")
        rows = self.db.query(sql + (" WHERE a.agent_id=?" if agent_id else "") + " ORDER BY a.name",
                             (agent_id,) if agent_id else ())
        return rows
