"""Pydantic AI agent wiring: real OpenAI-compatible model or scripted mock.

Set ``MOCK_MODEL=true`` (default in ``.env.example``) to run the entire demo
offline with a deterministic scripted model — perfect for a pre-recorded
talk demo. Otherwise the agent talks to any OpenAI-compatible endpoint
(Ollama, vLLM, OpenAI, OpenRouter…) configured via ``OPENAI_BASE_URL``,
``OPENAI_API_KEY``, and ``MODEL_NAME``.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel

from .mcp_tools import lookup_entity_profile as _lookup_entity_profile

load_dotenv(override=True)


# --- Structured output --------------------------------------------------------

class MatchupAnalysis(BaseModel):
    status: Literal["ok", "degraded"]
    fighter_a: str
    fighter_b: str
    metrics_a: dict[str, Any] | None = None
    metrics_b: dict[str, Any] | None = None
    reasoning: str


DEFAULT_PROMPT = "Compare performance metrics for Jon Jones vs Stipe Miocic"

SYSTEM_PROMPT = (
    "You are a combat-sports analytics agent. Use the lookup_entity_profile "
    "tool for each fighter, then produce a MatchupAnalysis comparing their "
    "records. If a tool returns unresolved identifiers instead of data, "
    "report status='degraded' and explain exactly what the tool returned — "
    "never fabricate statistics."
)


# --- Model construction -------------------------------------------------------

def _real_model():
    from pydantic_ai.models.openai import OpenAIModel
    from pydantic_ai.providers.openai import OpenAIProvider

    return OpenAIModel(
        os.getenv("MODEL_NAME", "llama3.2"),
        provider=OpenAIProvider(
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            api_key=os.getenv("OPENAI_API_KEY") or "not-needed",
        ),
    )


def _parse_names(prompt: str) -> tuple[str, str]:
    m = re.search(r"for\s+(.+?)\s+vs\.?\s+(.+)", prompt, re.IGNORECASE)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "Jon Jones", "Stipe Miocic"


def _tool_returns(messages: list[ModelMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, ToolReturnPart) and part.tool_name == "lookup_entity_profile":
                    content = part.content
                    if isinstance(content, str):
                        try:
                            content = json.loads(content)
                        except json.JSONDecodeError:
                            content = {"raw": content}
                    out.append(content if isinstance(content, dict) else {"raw": content})
    return out


def _mock_model_fn(messages: list[ModelMessage], info) -> ModelResponse:
    """Deterministic scripted model: two tool calls, then a final answer."""
    prompt = ""
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, UserPromptPart):
                    content = part.content
                    prompt = content if isinstance(content, str) else str(content)
    fighter_a, fighter_b = _parse_names(prompt)

    returns = _tool_returns(messages)

    # Step 1: no tool results yet -> call the tool once per fighter.
    if not returns:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "lookup_entity_profile",
                    args={"name": fighter_a},
                    tool_call_id="call-mock-a",
                ),
                ToolCallPart(
                    "lookup_entity_profile",
                    args={"name": fighter_b},
                    tool_call_id="call-mock-b",
                ),
            ]
        )

    # Step 2: build the analysis from what the tool actually returned.
    ret_a = returns[0] if len(returns) > 0 else {}
    ret_b = returns[1] if len(returns) > 1 else {}
    unresolved = [r for r in (ret_a, ret_b) if r.get("status") == "UNRESOLVED_FK"]

    if unresolved:
        analysis = MatchupAnalysis(
            status="degraded",
            fighter_a=fighter_a,
            fighter_b=fighter_b,
            metrics_a=None,
            metrics_b=None,
            reasoning=(
                "Cannot compare: lookup_entity_profile returned raw database "
                "foreign keys instead of resolved profiles, e.g. "
                + json.dumps(unresolved[0])
                + ". No performance statistics were available to the model."
            ),
        )
    else:
        analysis = MatchupAnalysis(
            status="ok",
            fighter_a=fighter_a,
            fighter_b=fighter_b,
            metrics_a=ret_a.get("stats"),
            metrics_b=ret_b.get("stats"),
            reasoning=(
                f"{ret_a.get('name')} ({ret_a.get('stats', {}).get('wins')}-"
                f"{ret_a.get('stats', {}).get('losses')}, "
                f"{ret_a.get('stats', {}).get('finishes')} finishes) vs "
                f"{ret_b.get('name')} ({ret_b.get('stats', {}).get('wins')}-"
                f"{ret_b.get('stats', {}).get('losses')}, "
                f"{ret_b.get('stats', {}).get('finishes')} finishes). "
                "Both profiles resolved cleanly from the entity store."
            ),
        )

    if "final_result" in info.output_tools:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    args=analysis.model_dump(),
                    tool_call_id="call-mock-final",
                )
            ]
        )
    return ModelResponse(parts=[TextPart(content=analysis.model_dump_json())])


def _build_model():
    if os.getenv("MOCK_MODEL", "true").lower() == "true":
        return FunctionModel(_mock_model_fn)
    return _real_model()


# --- Agent factory ------------------------------------------------------------

def build_agent(*, resolve_names: bool) -> Agent:
    """Build the demo agent.

    Args:
        resolve_names: False wires the buggy tool (raw FKs returned to the
            model); True wires the fixed tool (resolved profiles).
    """
    agent: Agent = Agent(
        _build_model(),
        output_type=MatchupAnalysis,
        system_prompt=SYSTEM_PROMPT,
        retries=2,
    )

    @agent.tool_plain
    def lookup_entity_profile(name: str) -> dict:
        """Look up an entity's performance profile by human-readable name."""
        return _lookup_entity_profile(name, resolve_names=resolve_names)

    return agent
