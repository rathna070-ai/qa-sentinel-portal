"""Plan stage: Requirement Readiness Reviewer."""
from __future__ import annotations

import re

from pydantic import BaseModel

from .base import Agent, AgentResult, Finding

GWT = re.compile(r"\bgiven\b.*\bwhen\b.*\bthen\b", re.I | re.S)


class StoryReview(BaseModel):
    readiness_score: int
    testability_issues: list[str]
    missing_scenarios: list[str]
    rewritten_acceptance_criteria: list[str]
    questions_for_product_owner: list[str]


class RequirementReviewer(Agent):
    id = "requirement_reviewer"
    name = "Requirement Readiness"
    stage = "plan"
    color = "violet"
    summary = ("Checks each user story against the team's definition of ready: acceptance criteria present "
               "and testable, no vague wording, sized small enough to test inside a sprint.")
    reads = ["User stories", "Acceptance criteria", "Story points"]
    produces = "readiness findings"
    audience = "QA Lead"
    builds_on = ["ui US reviewer (n8n user-story reviewer)", "Prompt template userstory review"]

    def run(self, ctx) -> AgentResult:
        rules = ctx.rules["requirements"]
        res = AgentResult()
        open_states = {"New", "Active", "Approved", "Committed"}
        reviewed = ready = 0
        for s in ctx.stories():
            if s["state"] not in open_states:
                continue
            reviewed += 1
            issues = self.check(s, rules)
            if not issues:
                ready += 1
            for key, sev, text in issues:
                res.findings.append(Finding(
                    agent_id=self.id, key=f"{key}:{s['id']}", severity=sev, audience="QA Lead",
                    title=f"#{s['id']} {s['title']}: {text}", target=f"#{s['id']}",
                    detail=f"Story in {s['area']} ({ctx.iteration_name(s['iteration'])}) is not ready to test: {text}.",
                    suggestion=self.suggest(key),
                    evidence={"acceptance_criteria": s["acceptance_criteria"], "points": s["story_points"]}))
        res.metrics = {"open_stories_reviewed": reviewed, "ready": ready,
                       "readiness_rate": round(ready / reviewed, 2) if reviewed else 1.0}
        return res

    @staticmethod
    def check(s: dict, rules: dict) -> list[tuple[str, str, str]]:
        out = []
        ac = s.get("acceptance_criteria") or []
        if not ac:
            out.append(("no-ac", "high", "no acceptance criteria"))
        elif len(ac) < rules["min_acceptance_criteria"]:
            out.append(("thin-ac", "medium", f"only {len(ac)} acceptance criterion"))
        text = " ".join(ac + [s.get("description", "")]).lower()
        vague = sorted({t for t in rules["vague_terms"] if re.search(rf"\b{re.escape(t)}\b", text)})
        if vague:
            out.append(("vague", "medium", "vague wording: " + ", ".join(vague)))
        if ac and not any(GWT.search(a) for a in ac) and not any(re.search(r"\d", a) for a in ac):
            out.append(("untestable-ac", "medium", "criteria have neither Given/When/Then nor measurable values"))
        if (s.get("story_points") or 0) > rules["max_story_points"]:
            out.append(("too-big", "medium", f"{s['story_points']} points — split before testing"))
        if not s.get("story_points"):
            out.append(("unsized", "low", "not estimated"))
        if len(s.get("description", "")) < rules["min_description_chars"]:
            out.append(("thin-desc", "low", "description too short to derive test data"))
        return out

    @staticmethod
    def suggest(key: str) -> str:
        return {
            "no-ac": "Add at least two Given/When/Then criteria before the story enters the sprint.",
            "thin-ac": "Add the unhappy path and one boundary as criteria.",
            "vague": "Replace the vague words with measurable outcomes (time, count, format).",
            "untestable-ac": "Rewrite each criterion as Given/When/Then or give a measurable value.",
            "too-big": "Split by workflow step or by business rule so each part fits one sprint.",
            "unsized": "Estimate with the team in refinement.",
            "thin-desc": "Describe the user, the goal and the data involved.",
        }.get(key, "")

    def deep_review(self, ctx, story: dict) -> StoryReview:
        """On-demand Claude review of one story (from the Plan page). Needs SENTINEL_LLM=anthropic."""
        system = ("You are a senior QA analyst reviewing a user story for testability before sprint planning. "
                  "Be concrete and brief. Score readiness 0-100. Rewrite acceptance criteria as Given/When/Then. "
                  "Never invent business rules: list unknowns as questions for the product owner.")
        prompt = (f"Title: {story['title']}\nArea: {story['area']}\nDescription: {story['description']}\n"
                  "Acceptance criteria:\n" + "\n".join(f"- {a}" for a in story["acceptance_criteria"] or ["(none)"]))
        return ctx.llm.structured(system, prompt, StoryReview)
