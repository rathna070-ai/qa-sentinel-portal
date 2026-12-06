"""Agent contract shared by every QA Sentinel sub-agent."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ("high", "medium", "low")
AUDIENCES = ("QA Lead", "QA Tester", "Release Manager", "QA Manager")

# The end-to-end lifecycle, in order. Each agent belongs to exactly one stage.
STAGES = [
    {"id": "plan", "name": "Plan", "blurb": "Are the requirements testable?"},
    {"id": "design", "name": "Design", "blurb": "Which tests prove each story?"},
    {"id": "automate", "name": "Automate", "blurb": "What should run without a person?"},
    {"id": "execute", "name": "Execute", "blurb": "What did the runs tell us?"},
    {"id": "analyze", "name": "Analyze", "blurb": "Where do defects come from?"},
    {"id": "release", "name": "Release", "blurb": "Go or no-go, and what to report?"},
]


@dataclass
class Finding:
    agent_id: str
    key: str                     # stable identity inside the agent, e.g. "no-ac:1002"
    title: str
    detail: str
    severity: str
    audience: str
    target: str = ""             # work item id, area, sprint …
    suggestion: str = ""
    evidence: dict = field(default_factory=dict)

    def __post_init__(self):
        assert self.severity in SEVERITIES, self.severity
        assert self.audience in AUDIENCES, self.audience

    @property
    def fingerprint(self) -> str:
        return hashlib.sha1(f"{self.agent_id}|{self.key}".encode()).hexdigest()[:16]


@dataclass
class Artifact:
    kind: str   # markdown | gherkin | typescript | csv | json
    name: str
    content: str


@dataclass
class AgentResult:
    findings: list[Finding] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    mode: str = "built-in"        # built-in | connected | llm


class Agent:
    id: str = ""
    name: str = ""
    stage: str = ""
    color: str = "blue"
    summary: str = ""
    reads: list[str] = []
    produces: str = ""
    audience: str = "QA Lead"
    builds_on: list[str] = []     # workspace tools this agent absorbs or hands off to
    connector: str | None = None  # key in connectors.TOOLS

    def run(self, ctx: "RunContext") -> AgentResult:  # noqa: F821
        raise NotImplementedError

    def describe(self) -> dict:
        return {k: getattr(self, k) for k in
                ("id", "name", "stage", "color", "summary", "reads", "produces", "audience", "builds_on", "connector")}


@dataclass
class RunContext:
    snapshot: dict
    rules: dict
    llm: Any
    settings: Any
    db: Any
    outputs: dict = field(default_factory=dict)   # agent_id -> AgentResult, for downstream agents

    # Convenience indexes
    def stories(self) -> list[dict]:
        return self.snapshot["stories"]

    def story(self, sid: int) -> dict | None:
        return next((s for s in self.snapshot["stories"] if s["id"] == sid), None)

    def bugs_for(self, sid: int) -> list[dict]:
        return [b for b in self.snapshot["bugs"] if b.get("story_id") == sid]

    def tests_for(self, sid: int) -> list[dict]:
        return [t for t in self.snapshot["test_cases"] if t.get("story_id") == sid]

    def iteration_name(self, it_id: str) -> str:
        return next((i["name"] for i in self.snapshot["iterations"] if i["id"] == it_id), it_id)
