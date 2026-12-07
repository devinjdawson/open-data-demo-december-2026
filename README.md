# Sovereign AI Observability Demo

Standalone, shareable companion repo for the IBM open-source talk
**"Achieving Data Sovereignty with a Self-Hosted AI Factory Observability Stack"**.

It demonstrates why a production AI agent needs **two** self-hosted
observability layers — and how each catches a failure the other is blind to:

| Failure mode | Demo scenario | Who catches it |
|---|---|---|
| Infra crash: unhandled PostgreSQL exception | `POST /demo/infra-error` | **GlitchTip / Sentry** (full stack trace + request context) |
| Logic bug: MCP tool returns raw DB foreign keys instead of resolved names — **no exception raised** | `POST /demo/mcp-id-bug` | **Langfuse** (the tool-call span payload shows the `UNRESOLVED_FK` UUIDs) |
| Healthy run: fixed tool, clean structured output | `POST /demo/healthy` | **Langfuse** (before/after trace comparison: latency, tokens, clean tool JSON) |

The second bug is the point of the talk: traditional APM stays completely
silent when a tool starves the model of usable data. LLM-level tracing is
the only place the failure is visible. **Zero telemetry leaves your
infrastructure** — Langfuse and GlitchTip are self-hosted, and Logfire runs
with `send_to_logfire=False`.

## Stack

- **FastAPI** — demo service
- **Pydantic AI** — agent framework (fully instrumented: every model
  request, tool call, and validation becomes an OTel span)
- **Logfire / OpenTelemetry** — span pipeline (`send_to_logfire=False`,
  OTLP export to Langfuse, `scrubbing=False` so session/trace IDs render)
- **Langfuse (self-hosted)** — LLM/agent traces
- **GlitchTip / Sentry (self-hosted)** — application exceptions
- **TracerProvider isolation** — Sentry is initialized with the plain SDK
  (no `SentrySpanProcessor`), so it never fights Logfire over the global
  OTel TracerProvider

## Quickstart

```bash
# 1. Install (Python 3.11+)
uv sync                      # or: python -m venv .venv && pip install -e .

# 2. Configure
cp .env.example .env         # then edit .env

# 3. Run the server
uvicorn app.main:app --port 8000

# 4. Trigger all three scenarios (second terminal)
python scripts/run_demo.py
```

### Run with zero credentials

The defaults in `.env.example` work out of the box for a dry run:
`MOCK_MODEL=true` uses a deterministic scripted model (no LLM endpoint
needed), and missing Sentry/Langfuse credentials simply disable those
exporters. You can verify all three HTTP scenarios immediately, then add
credentials to see the traces land in your dashboards.

### Environment variables

| Variable | Purpose |
|---|---|
| `SENTRY_DSN` | GlitchTip or Sentry DSN (empty = disabled) |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | Self-hosted Langfuse OTLP export (empty keys = disabled) |
| `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `MODEL_NAME` | Any OpenAI-compatible endpoint (Ollama, vLLM, OpenAI, …) |
| `MOCK_MODEL` | `true` = scripted offline model; `false` = real LLM |
| `TELEMETRY_ENABLED` | `false` = disable all exporters |
| `ENVIRONMENT` | Sentry/GlitchTip environment tag |

## Repository layout

```text
app/
├── main.py        # FastAPI server: the three demo endpoints
├── telemetry.py   # Logfire/OTel -> Langfuse + Sentry init (TracerProvider-safe)
├── agent.py       # Pydantic AI agent, structured output, mock/real model
└── mcp_tools.py   # Simulated MCP-style tool: buggy (raw FKs) vs fixed (resolved)
scripts/
└── run_demo.py    # CLI runner triggering all scenarios sequentially
```

## What to look for in the dashboards

**GlitchTip/Sentry** — after `POST /demo/infra-error`:
the `ConnectionError: PostgreSQL connection pool exhausted on
replica-02…` issue with the full Python stack trace pointing into
`app/main.py`.

**Langfuse** — after running `mcp-id-bug` then `healthy`:
two traces for the same prompt. Open the `lookup_entity_profile` tool-call
span in each. The buggy trace's output payload contains
`{"entity_uuid": "8f14e45f-…", "name": null, "status": "UNRESOLVED_FK"}` —
the exact moment the model was starved of data. The healthy trace shows
resolved profiles and `status: ok` structured output.

## Roadmap (the "what's next" slide)

This foundation is what makes the autonomous loop possible: same OTel
pipeline, extended with automated evaluations, dataset export for
fine-tuning, PII redaction before export, and CI/CD-driven self-healing
(GitLab + Beads/Dolt). Part 2.
