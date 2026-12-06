"""Optional LLM layer (Claude). Every agent also works without it.

Where the LLM is, and is not: it drafts prose and structured test-case data that a person reviews.
It never writes to ADO, never sends mail, never approves a finding and never writes automation
code (automation skeletons are generated deterministically from approved test cases).
"""
from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from .config import Settings

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    pass


class LLM:
    def __init__(self, settings: Settings):
        self.provider = settings.llm_provider
        self.model = settings.llm_model
        self._client = None

    @property
    def enabled(self) -> bool:
        return self.provider == "anthropic"

    def status(self) -> str:
        if not self.enabled:
            return "offline (rules only) — set SENTINEL_LLM=anthropic to enable Claude"
        return f"Claude · {self.model}"

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise LLMUnavailable("the anthropic package is not installed") from exc
            # Zero-arg client: picks up `ant auth login` or ANTHROPIC_API_KEY.
            self._client = anthropic.Anthropic()
        return self._client

    def structured(self, system: str, prompt: str, schema: type[T], effort: str = "medium") -> T:
        if not self.enabled:
            raise LLMUnavailable("LLM is disabled")
        import anthropic

        client = self._get_client()
        try:
            response = client.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system,
                output_config={"effort": effort},
                messages=[{"role": "user", "content": prompt}],
                output_format=schema,
            )
        except anthropic.AuthenticationError as exc:
            raise LLMUnavailable("Claude credentials missing: run `ant auth login` or set ANTHROPIC_API_KEY") from exc
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable("Claude rate limit reached; try again shortly") from exc
        except anthropic.APIStatusError as exc:
            raise LLMUnavailable(f"Claude API error {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable("cannot reach the Claude API") from exc
        if response.stop_reason == "refusal":
            raise LLMUnavailable("the model declined this request")
        if response.parsed_output is None:
            raise LLMUnavailable(f"no structured output (stop_reason={response.stop_reason})")
        return response.parsed_output
