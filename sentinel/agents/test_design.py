"""Design stage: Test Designer. Turns acceptance criteria into reviewable test cases."""
from __future__ import annotations

import json
import re

from pydantic import BaseModel

from ..db import now
from .base import Agent, AgentResult, Finding

GWT = re.compile(r"given\s+(?P<given>.+?),?\s+when\s+(?P<when>.+?),?\s+then\s+(?P<then>.+)", re.I | re.S)
LIMIT = re.compile(r"(up to|within|after|beyond|more than|less than|over)\s+(\d+)\s*([a-zA-Z%]+)", re.I)


class DraftCase(BaseModel):
    title: str
    preconditions: str
    steps: list[str]
    expected: str
    priority: int
    kind: str  # positive | negative | boundary | security | accessibility


class DraftSet(BaseModel):
    cases: list[DraftCase]


class TestDesigner(Agent):
    id = "test_designer"
    name = "Test Designer"
    stage = "design"
    color = "blue"
    summary = ("Drafts test cases from each story's acceptance criteria — positive, negative and boundary — "
               "and flags stories that are being built with no tests behind them. Drafts wait for a QA lead.")
    reads = ["User stories", "Acceptance criteria", "Existing test cases"]
    produces = "draft test cases · coverage gaps"
    audience = "QA Lead"
    builds_on = ["user-story-to-tests-updated-ui", "enterprise-testcase-gen", "AI test case generator (ADO)"]
    connector = "story_to_tests"

    def run(self, ctx) -> AgentResult:
        res = AgentResult()
        approved = {r["story_id"] for r in ctx.db.query("SELECT DISTINCT story_id FROM test_cases WHERE status='approved'")}
        in_flight = {"Active", "Resolved", "Closed"}
        covered = total = 0
        for s in ctx.stories():
            if s["state"] not in in_flight:
                continue
            total += 1
            if ctx.tests_for(s["id"]) or s["id"] in approved:
                covered += 1
                continue
            if s["state"] != "Active":
                continue  # resolved/closed without tests is a Hygiene Reviewer finding; don't report it twice
            res.findings.append(Finding(
                agent_id=self.id, key=f"no-tests:{s['id']}", severity="medium",
                audience="QA Tester", target=f"#{s['id']}",
                title=f"#{s['id']} {s['title']}: {s['state'].lower()} with no test cases",
                detail=f"{s['area']} story is {s['state']} but no test case is linked in ADO or approved in the portal.",
                suggestion="Open Design → generate drafts for this story, review them, approve the ones you keep.",
                evidence={"state": s["state"], "acceptance_criteria": len(s["acceptance_criteria"])}))
        res.metrics = {"in_flight_stories": total, "covered": covered,
                       "requirement_coverage": round(covered / total, 2) if total else 1.0}
        return res

    # ------------------------------------------------------------ generation
    def generate(self, ctx, story: dict, use_llm: bool) -> list[dict]:
        if use_llm and ctx.llm.enabled:
            drafts = self._llm(ctx, story)
            source, model = "llm", ctx.llm.model
        else:
            drafts = self.from_rules(story)
            source, model = "rules", None
        for d in drafts:
            ctx.db.execute(
                "INSERT INTO test_cases(story_id,title,preconditions,steps_json,expected,priority,kind,source,model,status,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?, 'draft', ?)",
                (story["id"], d["title"], d["preconditions"], json.dumps(d["steps"]), d["expected"],
                 d["priority"], d["kind"], source, model, now()))
        ctx.db.audit("Test Designer", "drafts_generated", None,
                     {"story": story["id"], "count": len(drafts), "source": source, "model": model})
        return drafts

    @staticmethod
    def from_rules(story: dict) -> list[dict]:
        out = []
        signed_in = False
        for i, ac in enumerate(story.get("acceptance_criteria") or [], 1):
            m = GWT.search(ac)
            if m:
                given, when, then = (m.group(g).strip().rstrip(".") for g in ("given", "when", "then"))
                signed_in |= "signed in" in given.lower()
                out.append({"title": f"{story['title']}: {then}", "preconditions": given.capitalize(),
                            "steps": [when.capitalize()], "expected": then.capitalize(),
                            "priority": 1 if i == 1 else 2, "kind": "positive"})
            else:
                out.append({"title": f"{story['title']}: {ac}", "preconditions": "Feature available to the user",
                            "steps": [f"Exercise: {ac}"], "expected": ac, "priority": 2, "kind": "positive"})
            for lm in LIMIT.finditer(ac):
                n, unit = int(lm.group(2)), lm.group(3)
                out.append({"title": f"{story['title']}: boundary at {n} {unit}", "preconditions": "Feature available",
                            "steps": [f"Use exactly {n} {unit}", f"Repeat with just over {n} {unit}"],
                            "expected": f"Exactly {n} {unit} behaves as in the criterion; just over {n} {unit} is handled "
                                        "as the opposite case with a clear message",
                            "priority": 2, "kind": "boundary"})
            if re.search(r"\b(only|not|no|rejected|declined|fails?)\b", ac, re.I):
                out.append({"title": f"{story['title']}: negative path for criterion {i}",
                            "preconditions": "Feature available", "steps": [f"Attempt the disallowed case in: {ac}"],
                            "expected": "The system refuses, shows a clear message and records nothing partial",
                            "priority": 2, "kind": "negative"})
        if signed_in:
            out.append({"title": f"{story['title']}: blocked when not signed in", "preconditions": "Signed out",
                        "steps": ["Open the feature's URL directly"], "expected": "Redirected to sign-in; no data shown",
                        "priority": 1, "kind": "security"})
        return out

    @staticmethod
    def _llm(ctx, story: dict) -> list[dict]:
        system = ("You are a senior test designer. Write concise, executable manual test cases for the story. "
                  "Cover each acceptance criterion with a positive case and add the negative, boundary, security "
                  "and accessibility cases a careful tester would add. Use only facts in the story; never invent "
                  "business rules. Priority 1 = must run every release, 3 = nice to have. 4-12 cases.")
        prompt = (f"Story #{story['id']}: {story['title']}\nArea: {story['area']}\nDescription: {story['description']}\n"
                  "Acceptance criteria:\n" + "\n".join(f"- {a}" for a in story["acceptance_criteria"] or ["(none)"]))
        result = ctx.llm.structured(system, prompt, DraftSet)
        return [c.model_dump() for c in result.cases]
