"""Thin wrapper around the Anthropic API. Any failure returns None — the coach
must never break a workout."""

import logging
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
    data: dict
    usage: Usage


async def generate(system: str, user_text: str, tool: dict, max_tokens: int = 600) -> LLMResult | None:
    """Call the model forcing `tool`; return its input dict + usage, or None on any error."""
    if not is_enabled():
        return None
    try:
        response = await _get_client().messages.create(
            model=config.COACH_MODEL,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_text}],
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
        )
        block = next(
            (b for b in response.content if getattr(b, "type", None) == "tool_use" and b.name == tool["name"]),
            None,
        )
        if block is None or not isinstance(block.input, dict):
            logger.warning("coach: model returned no tool_use block")
            return None
        u = response.usage
        usage = Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_creation=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )
        return LLMResult(data=block.input, usage=usage)
    except Exception as exc:  # noqa: BLE001 — timeouts, API errors, bad payloads
        # Log only the exception type: never the key or request body.
        logger.warning("coach: model call failed (%s)", type(exc).__name__)
        return None
