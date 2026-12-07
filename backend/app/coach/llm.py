"""Thin wrapper around the Anthropic API. Failures never raise — the coach must
never break a workout; they come back as an LLMResult with `error_type` set."""

import json
import logging
import time
from dataclasses import dataclass

from app import config
from app.coach.models import Usage

logger = logging.getLogger("gymcoach.coach")

_client = None


def is_enabled() -> bool:
    return bool(config.ANTHROPIC_API_KEY)


def _get_client():
    """Lazy async client. max_retries=1: the SDK retries 429/5xx/529 once, no storms."""
    global _client
    if _client is None:
        from anthropic import AsyncAnthropic

        _client = AsyncAnthropic(
            api_key=config.ANTHROPIC_API_KEY,
            timeout=config.COACH_TIMEOUT_SECONDS,
            max_retries=1,
        )
    return _client


@dataclass
class LLMResult:
    """Outcome of one model call. `data` is None when there is no usable answer
    (see `error_type`); `usage` is filled whenever the API answered, even if the
    answer was unusable. `error_type` is only an exception class name — never text."""

    data: dict | None
    usage: Usage
    error_type: str | None = None
    duration_ms: int = 0


def _output_schema(tool: dict) -> dict:
    """Structured-output schema for `tool`. Sonnet/Opus 5.5 reject forced tool use
    (tool_choice any/tool -> 400), so the answer shape is enforced via
    output_config.format instead; unsupported keywords (minItems/maxItems) are
    moved into descriptions by the SDK and re-checked by the routes."""
    from anthropic import transform_schema

    return transform_schema(tool["input_schema"])


async def generate(system: str, user_text: str, tool: dict, max_tokens: int = 1500) -> LLMResult:
    """Ask the model for a JSON object shaped like `tool`'s input schema. Always
    returns an LLMResult: `data` None + `error_type` set on any failure."""
    if not is_enabled():
        return LLMResult(data=None, usage=Usage(), error_type="Disabled")
    started = time.monotonic()
    usage = Usage()

    def elapsed() -> int:
        return int((time.monotonic() - started) * 1000)

    try:
        response = await _get_client().messages.create(
            model=config.COACH_MODEL,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_text}],
            output_config={"format": {"type": "json_schema", "schema": _output_schema(tool)}},
        )
        u = response.usage
        usage = Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_creation=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
        try:
            data = json.loads(text) if text else None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            stop = getattr(response, "stop_reason", None)
            logger.warning("coach: model returned no JSON object (stop_reason=%s)", stop)
            # A cut-off answer is a budget problem, not a model problem: keep it distinguishable.
            error = "MaxTokens" if stop == "max_tokens" else "InvalidResponse"
            return LLMResult(data=None, usage=usage, error_type=error, duration_ms=elapsed())
        return LLMResult(data=data, usage=usage, duration_ms=elapsed())
    except Exception as exc:  # noqa: BLE001 — timeouts, API errors, bad payloads
        # Log only the exception type: never the key or request body.
        logger.warning("coach: model call failed (%s)", type(exc).__name__)
        return LLMResult(data=None, usage=usage, error_type=type(exc).__name__, duration_ms=elapsed())
