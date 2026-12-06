import json
import sqlite3

import pytest

from sentinel import create_app
from sentinel.ado import PEOPLE_FIELDS, ReadOnlyViolation, assert_read_only, strip_people
from sentinel.agents import BY_ID, REGISTRY, STAGES
from sentinel.agents.automation import to_gherkin, to_playwright
from sentinel.agents.test_design import TestDesigner
from sentinel.config import Settings
from sentinel.db import Database
from sentinel.orchestrator import Orchestrator
from sentinel.review import ReviewError, transition


@pytest.fixture
def settings(tmp_path):
    s = Settings()
    s.data_source = "demo"
    s.llm_provider = "offline"
    s.db_path = tmp_path / "t.db"
    s.outbox = tmp_path / "outbox"
    s.smtp_host = ""
    s.tools = {k: "" for k in s.tools}  # no network in tests
    return s


@pytest.fixture
def orch(settings):
    return Orchestrator(settings, Database(settings.db_path))


# ----------------------------------------------------------------- read-only ADO
@pytest.mark.parametrize("method,url", [
    ("PATCH", "https://dev.azure.com/o/p/_apis/wit/workitems/1"),
    ("POST", "https://dev.azure.com/o/p/_apis/wit/workitems/$Bug"),
    ("DELETE", "https://dev.azure.com/o/p/_apis/wit/workitems/1"),
    ("POST", "https://dev.azure.com/o/p/_apis/test/runs"),
    ("PUT", "https://dev.azure.com/o/p/_apis/wit/wiql"),
])
def test_ado_client_refuses_writes(method, url):
    with pytest.raises(ReadOnlyViolation):
        assert_read_only(method, url)


def test_ado_client_allows_reads_and_wiql():
    assert_read_only("GET", "https://dev.azure.com/o/p/_apis/wit/workitems?ids=1")
    assert_read_only("POST", "https://dev.azure.com/o/p/_apis/wit/wiql?api-version=7.1")


def test_people_fields_are_dropped():
    fields = {f: "Someone" for f in PEOPLE_FIELDS} | {"System.Title": "x"}
    assert strip_people(fields) == {"System.Title": "x"}


# ------------------------------------------------------------------ agents
def test_every_stage_has_an_agent_and_ids_are_unique():
    assert {a.stage for a in REGISTRY} == {s["id"] for s in STAGES}
    assert len(BY_ID) == len(REGISTRY) == 10


def test_full_run_produces_findings_from_every_agent(orch):
    out = orch.run()
    for a in REGISTRY:
        assert out["summary"][a.id]["status"] == "ok", a.id
    assert out["summary"]["_reconcile"]["new"] > 20


def test_no_finding_or_metric_names_a_person(orch):
    orch.run()
    blob = json.dumps(orch.db.query("SELECT * FROM findings")) + json.dumps(orch.latest_metrics())
    for word in ("assigned", "AssignedTo", "CreatedBy", "tester_name", "developer"):
        assert word.lower() not in blob.lower()


def test_release_gate_reports_no_go_on_demo_data(orch):
    orch.run()
    m = orch.latest_metrics()["release_gate"]["metrics"]
    assert m["verdict"] == "NO-GO"
    assert any(not g["pass"] for g in m["gate"])


# --------------------------------------------------------------- review loop
def test_only_qa_lead_can_approve_and_approval_mails(orch, settings):
    orch.run()
    f = orch.db.one("SELECT * FROM findings WHERE status='proposed' LIMIT 1")
    with pytest.raises(ReviewError):
        transition(orch.db, settings, f["id"], "approve", "QA Tester")
    res = transition(orch.db, settings, f["id"], "approve", "QA Lead")
    assert res["status"] == "notified"
    mail = (settings.outbox / f"finding-{f['id']}.eml").read_text()
    assert "qa-" in mail or "release-mgmt" in mail  # role list, not a person
    actions = [r["action"] for r in orch.db.query("SELECT action FROM audit WHERE finding_id=?", (f["id"],))]
    assert actions == ["found", "approve", "notified"]


def test_rejected_cannot_be_approved(orch, settings):
    orch.run()
    f = orch.db.one("SELECT * FROM findings WHERE status='proposed' LIMIT 1")
    transition(orch.db, settings, f["id"], "reject", "QA Lead")
    with pytest.raises(ReviewError):
        transition(orch.db, settings, f["id"], "approve", "QA Lead")


def test_next_run_closes_what_no_longer_reproduces(orch, settings):
    orch.run()
    target = orch.db.one("SELECT * FROM findings WHERE agent_id='hygiene_reviewer' AND title LIKE '%no repro steps%' LIMIT 1")
    transition(orch.db, settings, target["id"], "approve", "QA Lead")
    bug_id = int(target["target"].lstrip("#"))
    snap = orch.snapshot(refresh=True)
    for b in snap["bugs"]:
        if b["id"] == bug_id:
            b["repro_steps"] = "1. Sign in 2. Book 3. See error"
    orch.snapshot = lambda refresh=False: snap   # simulate the fix landing in ADO
    out = orch.run()
    assert out["summary"]["_reconcile"]["closed"] >= 1
    assert orch.db.one("SELECT status FROM findings WHERE id=?", (target["id"],))["status"] == "closed"


def test_audit_is_append_only(orch):
    orch.db.audit("QA Lead", "x")
    with pytest.raises(sqlite3.DatabaseError):
        orch.db.execute("UPDATE audit SET action='y'")
    with pytest.raises(sqlite3.DatabaseError):
        orch.db.execute("DELETE FROM audit")


# ---------------------------------------------------------- design → automate
def test_rules_engine_derives_positive_boundary_and_negative_cases():
    story = {"id": 1, "title": "Upload card", "acceptance_criteria": [
        "Accepted formats: JPG, PNG up to 5 MB",
        "Given a signed in patient, When they upload a blurry image, Then it is rejected with a retake prompt"]}
    cases = TestDesigner.from_rules(story)
    kinds = {c["kind"] for c in cases}
    assert {"positive", "boundary", "negative", "security"} <= kinds


def test_approved_cases_become_gherkin_and_playwright(orch):
    ctx = orch.context()
    story = ctx.story(1000)
    BY_ID["test_designer"].generate(ctx, story, use_llm=False)
    orch.db.execute("UPDATE test_cases SET status='approved'")
    orch.run()
    names = [a["name"] for a in orch.latest_artifacts("automation_engineer")]
    assert any(n.endswith(".feature") for n in names) and any(n.endswith(".spec.ts") for n in names)
    cases = orch.db.query("SELECT * FROM test_cases")
    assert "Scenario:" in to_gherkin(story, 1000, cases)
    assert "test.fixme" in to_playwright(story, 1000, cases)


def test_llm_disabled_by_default_raises_cleanly(orch):
    from sentinel.llm import LLMUnavailable
    with pytest.raises(LLMUnavailable):
        BY_ID["requirement_reviewer"].deep_review(orch.context(), orch.context().story(1000))


# --------------------------------------------------------------------- web
def test_every_page_renders(settings):
    app = create_app(settings)
    c = app.test_client()
    pages = ["/", "/review", "/review?status=all", "/plan", "/design", "/design?story=1000", "/automation",
             "/insights", "/release", "/audit", "/settings", "/api/summary", "/api/findings"]
    pages += [f"/agents/{a.id}" for a in REGISTRY]
    for p in pages:
        r = c.get(p)
        assert r.status_code == 200, p


def test_tester_role_cannot_approve_via_web(settings):
    app = create_app(settings)
    c = app.test_client()
    c.get("/")
    db = app.config["DB"]
    fid = db.one("SELECT id FROM findings WHERE status='proposed' LIMIT 1")["id"]
    c.post("/role", data={"role": "QA Tester"})
    c.post(f"/findings/{fid}/approve")
    assert db.one("SELECT status FROM findings WHERE id=?", (fid,))["status"] == "proposed"
    c.post("/role", data={"role": "QA Lead"})
    c.post(f"/findings/{fid}/approve")
    assert db.one("SELECT status FROM findings WHERE id=?", (fid,))["status"] == "notified"


# ------------------------------------------------------- shared PAT / ADO mapping
def test_pat_is_read_from_shared_env_file_without_copying(tmp_path, monkeypatch):
    from sentinel import config
    shared = tmp_path / "other.env"
    shared.write_text("ADO_PAT=from-shared-file\n")
    monkeypatch.delenv("ADO_PAT", raising=False)
    monkeypatch.setenv("SENTINEL_SHARED_ENV", str(shared))
    monkeypatch.setattr("keyring.get_password", lambda *a: None)
    assert config._secret("ADO_PAT") == "from-shared-file"
    assert config.secret_source("ADO_PAT").startswith("shared .env")


def test_found_in_environment_and_release_mapping():
    from sentinel.ado import _env_stage, _release_of
    assert [_env_stage(v) for v in ("Prod", "Production", "UAT", "Pre Prod", "QA", "")] == \
        ["Prod", "Prod", "UAT", "UAT", "QA", ""]
    assert _release_of("SAmple demo\Release 1\Sprint 4") == "Release 1"
