"""Flask app: the QA Sentinel portal."""
from __future__ import annotations

import csv
import io
import json
import zipfile

import markdown as md
from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template, request, session,
                   url_for)

from . import connectors
from .agents import BY_ID, REGISTRY, STAGES
from .agents.requirements import RequirementReviewer
from .config import Settings, load_rules, secret_source
from .db import Database, now
from .llm import LLM, LLMUnavailable
from .orchestrator import Orchestrator
from .review import ROLES, ReviewError, transition

STATUS_ORDER = ["proposed", "notified", "approved", "fixed", "rejected", "closed"]


def burnup_chart(snap: dict, w: int = 620, h: int = 240, pad: int = 40) -> dict | None:
    """Geometry for the current sprint's burn-up: completed vs ideal, with scope as a reference line."""
    from datetime import date
    cur = snap.get("current_iteration")
    it = next((i for i in snap["iterations"] if i["id"] == cur), None)
    series = snap.get("burnup", {}).get(cur, [])
    if not it or not series:
        return None
    start, end = date.fromisoformat(it["start"]), date.fromisoformat(it["end"])
    days = (end - start).days or 1
    scope = max(p["scope"] for p in series) or 1
    ymax = scope * 1.1

    def x(d: str) -> float:
        return round(pad + (date.fromisoformat(d) - start).days / days * (w - 2 * pad), 1)

    def y(v: float) -> float:
        return round(h - pad - v / ymax * (h - 2 * pad), 1)

    pts = [{"x": x(p["date"]), "y": y(p["completed"]), "date": p["date"], "v": p["completed"],
            "ideal": round(scope * (date.fromisoformat(p["date"]) - start).days / days, 1)} for p in series]
    return {"w": w, "h": h, "pad": pad, "name": it["name"], "scope": scope, "points": pts,
            "line": " ".join(f"{p['x']},{p['y']}" for p in pts),
            "ideal": f"{pad},{y(0)} {w - pad},{y(scope)}", "scope_y": y(scope), "base_y": y(0),
            "ticks": [{"y": y(v), "v": v} for v in (0, round(scope / 2), scope)],
            "start": it["start"], "end": it["end"]}


def create_app(settings: Settings | None = None) -> Flask:
    settings = settings or Settings()
    app = Flask(__name__)
    app.secret_key = settings.secret_key
    db = Database(settings.db_path)
    llm = LLM(settings)
    orch = Orchestrator(settings, db, llm)
    app.config.update(SETTINGS=settings, DB=db, ORCH=orch)

    def role() -> str:
        return session.get("role", "QA Lead")

    @app.context_processor
    def inject():
        counts = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) n FROM findings GROUP BY status")}
        last = db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
        return {"role": role(), "roles": ROLES, "stages": STAGES, "agents": REGISTRY, "counts": counts,
                "last_run": last, "settings": settings, "llm": llm, "nav": request.endpoint}

    @app.template_filter("md")
    def _md(text: str) -> str:
        return md.markdown(text or "", extensions=["tables"])

    @app.template_filter("pct")
    def _pct(v) -> str:
        return "—" if v is None else f"{round(float(v) * 100)}%"

    @app.template_filter("fromjson")
    def _fromjson(v):
        return json.loads(v) if v else {}

    def ensure_run():
        if not db.one("SELECT id FROM runs LIMIT 1"):
            orch.run(trigger="first start")

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def overview():
        ensure_run()
        metrics = orch.latest_metrics()
        by_agent = {r["agent_id"]: r for r in db.query(
            "SELECT agent_id, SUM(status='proposed') proposed, SUM(status IN ('proposed','approved','notified','fixed')) open "
            "FROM findings GROUP BY agent_id")}
        tools = [connectors.check(k, settings.tools.get(k, "")) for k in connectors.TOOLS]
        return render_template("overview.html", metrics=metrics, by_agent=by_agent, tools=tools)

    @app.post("/run")
    def run_all():
        result = orch.run(trigger=f"manual ({role()})")
        rec = result["summary"]["_reconcile"]
        flash(f"Run {result['run_id']} finished: {rec['new']} new, {rec['still_open']} still open, "
              f"{rec['closed']} closed, {rec['reopened']} reopened.")
        return redirect(request.referrer or url_for("overview"))

    @app.post("/agents/<agent_id>/run")
    def run_agent(agent_id):
        if agent_id not in BY_ID:
            abort(404)
        result = orch.run(only=[agent_id], trigger=f"manual ({role()})")
        rec = result["summary"]["_reconcile"]
        flash(f"{BY_ID[agent_id].name}: {rec['new']} new, {rec['closed']} closed.")
        return redirect(url_for("agent_detail", agent_id=agent_id))

    @app.get("/agents/<agent_id>")
    def agent_detail(agent_id):
        agent = BY_ID.get(agent_id) or abort(404)
        ensure_run()
        m = orch.latest_metrics().get(agent_id)
        findings = db.query("SELECT * FROM findings WHERE agent_id=? ORDER BY CASE severity WHEN 'high' THEN 0 "
                            "WHEN 'medium' THEN 1 ELSE 2 END, id", (agent_id,))
        arts = orch.latest_artifacts(agent_id)
        tool = connectors.check(agent.connector, settings.tools.get(agent.connector, "")) if agent.connector else None
        return render_template("agent.html", agent=agent, m=m, findings=findings, arts=arts, tool=tool)

    @app.get("/review")
    def review():
        ensure_run()
        status = request.args.get("status", "proposed")
        agent = request.args.get("agent", "")
        sql, args = "SELECT * FROM findings WHERE 1=1", []
        if status != "all":
            sql += " AND status=?"
            args.append(status)
        if agent:
            sql += " AND agent_id=?"
            args.append(agent)
        sql += " ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id"
        return render_template("review.html", findings=db.query(sql, tuple(args)), status=status,
                               agent_filter=agent, statuses=STATUS_ORDER)

    @app.post("/findings/<int:fid>/<action>")
    def act(fid, action):
        try:
            res = transition(db, settings, fid, action, role(), request.form.get("note", ""))
            flash(f"Finding {fid} is now {res['status']}.")
        except ReviewError as exc:
            flash(f"Not allowed: {exc}", "error")
        return redirect(request.referrer or url_for("review"))

    @app.post("/findings/bulk")
    def bulk():
        action = request.form.get("action")
        done = 0
        for fid in request.form.getlist("ids"):
            try:
                transition(db, settings, int(fid), action, role())
                done += 1
            except ReviewError as exc:
                flash(f"#{fid}: {exc}", "error")
        flash(f"{done} finding(s) updated.")
        return redirect(request.referrer or url_for("review"))

    @app.post("/role")
    def set_role():
        r = request.form.get("role")
        if r in ROLES:
            session["role"] = r
        return redirect(request.referrer or url_for("overview"))

    # ------------------------------------------------------------ plan / design
    @app.get("/plan")
    def plan():
        ctx = orch.context()
        rules = load_rules()["requirements"]
        rows = []
        for s in ctx.stories():
            issues = RequirementReviewer.check(s, rules)
            rows.append({**s, "issues": issues, "iteration_name": ctx.iteration_name(s["iteration"])})
        review_id = request.args.get("story", type=int)
        deep = session.pop("deep_review", None)
        ensure_run()
        return render_template("plan.html", rows=rows, deep=deep, review_id=review_id,
                               delivery=orch.latest_metrics().get("delivery_risk"), chart=burnup_chart(ctx.snapshot))

    @app.post("/plan/<int:sid>/deep-review")
    def deep_review(sid):
        ctx = orch.context()
        story = ctx.story(sid) or abort(404)
        try:
            result = BY_ID["requirement_reviewer"].deep_review(ctx, story)
            session["deep_review"] = {"story": sid, "model": llm.model, **result.model_dump()}
            db.audit(role(), "llm_story_review", None, {"story": sid, "model": llm.model})
        except LLMUnavailable as exc:
            flash(f"Claude review unavailable: {exc}", "error")
        return redirect(url_for("plan", story=sid) + f"#s{sid}")

    @app.get("/design")
    def design():
        ctx = orch.context()
        sid = request.args.get("story", type=int)
        cases = db.query("SELECT * FROM test_cases ORDER BY story_id, id")
        by_story = {}
        for c in cases:
            by_story.setdefault(c["story_id"], []).append(c)
        return render_template("design.html", stories=ctx.stories(), sid=sid, by_story=by_story,
                               selected=ctx.story(sid) if sid else None, ado_tests=ctx.tests_for(sid) if sid else [])

    @app.post("/design/<int:sid>/generate")
    def generate(sid):
        ctx = orch.context()
        story = ctx.story(sid) or abort(404)
        use_llm = request.form.get("engine") == "llm"
        try:
            drafts = BY_ID["test_designer"].generate(ctx, story, use_llm)
            flash(f"{len(drafts)} draft test case(s) for #{sid} — review each before approving.")
        except LLMUnavailable as exc:
            flash(f"Claude unavailable ({exc}); try the rules engine.", "error")
        return redirect(url_for("design", story=sid))

    @app.post("/testcases/<int:tid>/<action>")
    def testcase_action(tid, action):
        tc = db.one("SELECT * FROM test_cases WHERE id=?", (tid,)) or abort(404)
        if role() != "QA Lead":
            flash("Only a QA Lead can approve or reject test cases.", "error")
        elif action in ("approve", "reject") and tc["status"] == "draft":
            new = "approved" if action == "approve" else "rejected"
            db.execute("UPDATE test_cases SET status=?, reviewed_by_role=? WHERE id=?", (new, role(), tid))
            db.audit(role(), f"testcase_{new}", None, {"test_case": tid, "story": tc["story_id"]})
        elif action == "edit" and tc["status"] == "draft":
            steps = [s.strip() for s in request.form.get("steps", "").splitlines() if s.strip()]
            db.execute("UPDATE test_cases SET title=?, preconditions=?, steps_json=?, expected=? WHERE id=?",
                       (request.form["title"], request.form.get("preconditions", ""), json.dumps(steps),
                        request.form.get("expected", ""), tid))
            db.audit(role(), "testcase_edited", None, {"test_case": tid})
        return redirect(url_for("design", story=tc["story_id"]))

    @app.get("/design/export.csv")
    def export_cases():
        rows = db.query("SELECT * FROM test_cases WHERE status='approved' ORDER BY story_id, id")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Work Item Type", "Title", "Test Step", "Step Action", "Step Expected", "Priority", "Story"])
        for r in rows:
            steps = json.loads(r["steps_json"])
            w.writerow(["Test Case", r["title"], "", "", "", r["priority"], r["story_id"]])
            for i, st in enumerate(steps, 1):
                w.writerow(["", "", i, st, r["expected"] if i == len(steps) else "", "", ""])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=approved-test-cases.csv"})

    # ------------------------------------------------------- automate / insights
    @app.get("/automation")
    def automation():
        ensure_run()
        m = orch.latest_metrics()
        return render_template("automation.html", m=m, arts=orch.latest_artifacts("automation_engineer"),
                               approved=db.one("SELECT COUNT(*) n FROM test_cases WHERE status='approved'")["n"])

    @app.get("/artifacts/<int:aid>")
    def artifact(aid):
        a = db.one("SELECT * FROM artifacts WHERE id=?", (aid,)) or abort(404)
        if request.args.get("view"):
            return render_template("artifact.html", a=a)
        return Response(a["content"], mimetype="text/plain",
                        headers={"Content-Disposition": f"attachment; filename={a['name']}"})

    @app.get("/automation/bundle.zip")
    def bundle():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for a in orch.latest_artifacts("automation_engineer"):
                folder = "features" if a["kind"] == "gherkin" else "tests"
                z.writestr(f"{folder}/{a['name']}", a["content"])
        return Response(buf.getvalue(), mimetype="application/zip",
                        headers={"Content-Disposition": "attachment; filename=qa-sentinel-automation.zip"})

    @app.get("/insights")
    def insights():
        ensure_run()
        return render_template("insights.html", m=orch.latest_metrics())

    @app.get("/release")
    def release():
        ensure_run()
        arts = {a["name"]: a for a in orch.latest_artifacts("regression_reporting")}
        return render_template("release.html", m=orch.latest_metrics(), arts=arts)

    @app.get("/audit")
    def audit():
        return render_template("audit.html", rows=db.query("SELECT * FROM audit ORDER BY id DESC LIMIT 500"),
                               runs=db.query("SELECT * FROM runs ORDER BY id DESC LIMIT 20"))

    @app.get("/settings")
    def settings_page():
        tools = [(connectors.TOOLS[k], connectors.check(k, settings.tools.get(k, ""))) for k in connectors.TOOLS]
        return render_template("settings.html", tools=tools, rules=json.dumps(load_rules(), indent=2),
                               pat_set=bool(settings.data_source == "ado" and settings.ado_pat), pat_source=secret_source("ADO_PAT"))

    # ------------------------------------------------------------------- API
    @app.get("/api/summary")
    def api_summary():
        ensure_run()
        return jsonify({"agents": [a.describe() for a in REGISTRY], "metrics": {
            k: v["metrics"] for k, v in orch.latest_metrics().items()},
            "findings": {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) n FROM findings GROUP BY status")},
            "as_of": now()})

    @app.get("/api/findings")
    def api_findings():
        status = request.args.get("status")
        rows = db.query("SELECT * FROM findings" + (" WHERE status=?" if status else "") + " ORDER BY id",
                        (status,) if status else ())
        return jsonify(rows)

    @app.post("/api/run")
    def api_run():
        only = request.json.get("agents") if request.is_json else None
        return jsonify(orch.run(only=only, trigger="api"))

    return app
