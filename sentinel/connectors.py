"""Hand-off connectors to the QA tools already built in this workspace.

Each agent in the portal works on its own (built-in mode). When the matching tool is running
locally, the agent also reads from it (connected mode). Connectors only ever GET: the portal
never drives another tool's write endpoints on its own; a person does that from the tool's UI.
"""
from __future__ import annotations

from dataclasses import dataclass

import requests

TOOLS = {
    "web_test_toolkit": {
        "name": "Web Test Toolkit", "repo": "WebTestToolkit (Automation_Testing_Toolkit-C)",
        "what": "Records a flow, generates Selenium + Reqnroll BDD tests, runs them, self-heals locators.",
        "health": "/api/health",
    },
    "exploratory_agent": {
        "name": "Exploratory Testing Agent", "repo": "-exploratory-testing-agent",
        "what": "Explores a live web app over MCP, guided by RAG over past findings.",
        "health": "/api/health",
    },
    "defectdna": {
        "name": "DefectDNA", "repo": "DefectDNA (vrsaritli/DefectDNA)",
        "what": "AI root-cause analysis over ADO defects with RAG over approved RCAs, plus trends.",
        "health": "/health",
    },
    "llm_eval_platform": {
        "name": "LLM Eval Platform", "repo": "llm-eval-platform",
        "what": "Quality and safety release gate for GenAI applications.",
        "health": "/health",
    },
    "story_to_tests": {
        "name": "User Story → Tests", "repo": "user-story-to-tests-updated-ui",
        "what": "Generates test cases from a user story (Groq).",
        "health": "/api/health",
    },
}


@dataclass
class ToolStatus:
    key: str
    name: str
    url: str
    online: bool
    detail: str


def check(key: str, url: str, timeout: float = 1.5) -> ToolStatus:
    meta = TOOLS[key]
    if not url:
        return ToolStatus(key, meta["name"], "", False, "not configured")
    try:
        r = requests.get(url.rstrip("/") + meta["health"], timeout=timeout)
        return ToolStatus(key, meta["name"], url, r.ok, f"HTTP {r.status_code}")
    except requests.RequestException as exc:
        return ToolStatus(key, meta["name"], url, False, type(exc).__name__)


def get_json(url: str, path: str, timeout: float = 5.0):
    """Read-only fetch from a connected tool. Returns None when the tool is not reachable."""
    if not url:
        return None
    try:
        r = requests.get(url.rstrip("/") + path, timeout=timeout)
        return r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        return None
