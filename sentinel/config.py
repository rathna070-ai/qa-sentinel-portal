"""Settings, read from the environment (and an optional .env). No secret is ever written to disk."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # optional
    pass

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _secret(name: str) -> str:
    """Where a secret is looked up, in order:
    1. the process environment;
    2. Windows Credential Manager, service 'qa-sentinel';
    3. a shared .env named by SENTINEL_SHARED_ENV (e.g. DefectDNA's), read at call time and never copied.
    """
    value = _env(name)
    if value:
        return value
    try:
        import keyring
        value = keyring.get_password("qa-sentinel", name) or ""
    except Exception:
        value = ""
    if value:
        return value
    shared = _env("SENTINEL_SHARED_ENV")
    if shared and Path(shared).is_file():
        try:
            from dotenv import dotenv_values
            return (dotenv_values(shared).get(name) or "").strip()
        except ImportError:
            return ""
    return ""


def secret_source(name: str) -> str:
    """Where a secret would come from, for the Settings page (never the value)."""
    if _env(name):
        return "environment"
    try:
        import keyring
        if keyring.get_password("qa-sentinel", name):
            return "Windows Credential Manager (qa-sentinel)"
    except Exception:
        pass
    shared = _env("SENTINEL_SHARED_ENV")
    if shared and Path(shared).is_file():
        return f"shared .env ({shared})"
    return "not found"


@dataclass
class Settings:
    data_source: str = field(default_factory=lambda: _env("SENTINEL_DATA_SOURCE", "demo"))  # demo | ado
    ado_org: str = field(default_factory=lambda: _env("ADO_ORG"))
    ado_project: str = field(default_factory=lambda: _env("ADO_PROJECT"))
    ado_team: str = field(default_factory=lambda: _env("ADO_TEAM"))
    llm_provider: str = field(default_factory=lambda: _env("SENTINEL_LLM", "offline"))  # offline | anthropic
    llm_model: str = field(default_factory=lambda: _env("SENTINEL_LLM_MODEL", "claude-opus-5-5"))
    db_path: Path = field(default_factory=lambda: Path(_env("SENTINEL_DB", str(ROOT / "sentinel.db"))))
    outbox: Path = field(default_factory=lambda: Path(_env("SENTINEL_OUTBOX", str(ROOT / "outbox"))))
    smtp_host: str = field(default_factory=lambda: _env("SENTINEL_SMTP_HOST"))
    mail_from: str = field(default_factory=lambda: _env("SENTINEL_MAIL_FROM", "qa-sentinel@localhost"))
    secret_key: str = field(default_factory=lambda: _env("SENTINEL_SECRET_KEY", "dev-only-change-me"))
    # Existing tools that the portal's agents can hand off to. Empty = agent uses its built-in mode.
    tools: dict = field(default_factory=lambda: {
        "web_test_toolkit": _env("TOOL_WEB_TEST_TOOLKIT_URL", "http://localhost:5000"),
        "exploratory_agent": _env("TOOL_EXPLORATORY_AGENT_URL", "http://localhost:4000"),
        "defectdna": _env("TOOL_DEFECTDNA_URL", "http://127.0.0.1:8000"),
        "llm_eval_platform": _env("TOOL_LLM_EVAL_URL", ""),
        "story_to_tests": _env("TOOL_STORY_TO_TESTS_URL", "http://localhost:8080"),
    })

    @property
    def ado_pat(self) -> str:  # never stored on the object, read on demand
        return _secret("ADO_PAT")

    @property
    def roles_mail(self) -> dict:
        """Team distribution lists per role. Mail goes to a role list, never to one named person."""
        return {
            "QA Lead": _env("MAIL_QA_LEAD", "qa-leads@example.invalid"),
            "QA Tester": _env("MAIL_QA_TESTER", "qa-testers@example.invalid"),
            "Release Manager": _env("MAIL_RELEASE_MANAGER", "release-mgmt@example.invalid"),
            "QA Manager": _env("MAIL_QA_MANAGER", "qa-management@example.invalid"),
        }


def load_rules() -> dict:
    return json.loads((ROOT / "qa_rules.json").read_text(encoding="utf-8"))
