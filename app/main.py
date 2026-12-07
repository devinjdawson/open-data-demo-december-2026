"""FastAPI app exposing the three demo scenarios.

Run with:  uvicorn app.main:app --port 8000
"""

from __future__ import annotations

import asyncio

import logfire
from fastapi import FastAPI
from pydantic import BaseModel

from .agent import DEFAULT_PROMPT, build_agent
from .telemetry import setup_telemetry

setup_telemetry()

app = FastAPI(
    title="Sovereign AI Observability Demo",
    version="0.1.0",
    description=(
        "Standalone demo for the IBM open-source talk: self-hosted agent "
        "observability with Pydantic AI + Logfire/OTel -> Langfuse and "
        "Sentry/GlitchTip exception tracking. Zero cloud leak."
    ),
)
logfire.instrument_fastapi(app)


class DemoRequest(BaseModel):
    prompt: str = DEFAULT_PROMPT


@app.get("/")
async def root() -> dict:
    return {
        "demo": "sovereign-ai-observability",
        "scenarios": {
            "POST /demo/infra-error": "Bug 1 — unhandled DB exception -> GlitchTip/Sentry",
            "POST /demo/mcp-id-bug": "Bug 2 — tool returns raw FKs, no crash -> Langfuse trace",
            "POST /demo/healthy": "Fixed run — clean structured output -> Langfuse before/after",
        },
    }


@app.post("/demo/infra-error")
async def infra_error() -> dict:
    """Scenario A: infrastructure failure captured by GlitchTip/Sentry.

    Simulates a pre-flight state lookup against PostgreSQL that hits pool
    exhaustion. The exception is intentionally unhandled so Sentry's FastAPI
    integration captures the full stack trace and request context.
    """
    with logfire.span("db.preflight_state_lookup") as span:
        span.set_attribute("db.system", "postgresql")
        span.set_attribute("db.replica", "replica-02")
        await asyncio.sleep(0.2)
        raise ConnectionError(
            "PostgreSQL connection pool exhausted on replica-02: "
            "timeout after 5000ms"
        )


@app.post("/demo/mcp-id-bug")
async def mcp_id_bug(payload: DemoRequest | None = None) -> dict:
    """Scenario B: the logic bug traditional APM can never see.

    The agent's tool returns raw unresolved foreign keys instead of entity
    data. Nothing crashes — Sentry stays silent — but the Langfuse trace
    exposes the exact tool-call span payload that starved the model.
    """
    agent = build_agent(resolve_names=False)
    prompt = (payload or DemoRequest()).prompt
    with logfire.span("demo.mcp_id_bug", prompt=prompt):
        result = await agent.run(prompt)
    return {
        "scenario": "mcp-id-bug",
        "status": result.output.status,
        "output": result.output.model_dump(),
    }


@app.post("/demo/healthy")
async def healthy(payload: DemoRequest | None = None) -> dict:
    """Scenario C: the fixed run, for the Langfuse before/after comparison."""
    agent = build_agent(resolve_names=True)
    prompt = (payload or DemoRequest()).prompt
    with logfire.span("demo.healthy", prompt=prompt):
        result = await agent.run(prompt)
    return {
        "scenario": "healthy",
        "status": result.output.status,
        "output": result.output.model_dump(),
    }
