"""Telemetry bootstrap: one OTel pipeline, two self-hosted backends.

Design notes (this is the heart of the talk):

1. Langfuse (LLM/agent traces) receives spans over OTLP/HTTP. Logfire
   configures the *global* OpenTelemetry TracerProvider, and we attach an
   extra BatchSpanProcessor exporting to Langfuse's OTLP endpoint
   (``{LANGFUSE_HOST}/api/public/otel``) with Basic auth.

2. Sentry/GlitchTip (application exceptions) is initialized with the plain
   ``sentry_sdk.init(...)`` — we deliberately do NOT install Sentry's
   OpenTelemetry integration (``SentrySpanProcessor`` / ``setup_once`` on
   the global provider). That avoids the classic Python OTel
   TracerProvider collision where Sentry and Logfire fight over the global
   provider, producing orphaned traces or double-sampled spans.

3. Logfire's default PII scrubbing hides values for keys matching patterns
   like ``session`` and ``id``. For a self-hosted demo we disable scrubbing
   so session/trace identifiers render cleanly in Langfuse. In production
   you would instead customize the scrubbing callback to keep sensitive
   values inside your own infrastructure.

Everything is optional at runtime: missing credentials simply disable that
exporter, so the demo runs anywhere.
"""

from __future__ import annotations

import base64
import os

import logfire
from dotenv import load_dotenv

# override=True: the repo's .env must win over ambient (global) env vars so
# the demo exports to its own project, not a pre-existing global config.
load_dotenv(override=True)


def _langfuse_span_processor():
    """Build an OTLP span processor exporting to self-hosted Langfuse."""
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "")
    host = (
        os.getenv("LANGFUSE_HOST")
        or os.getenv("LANGFUSE_BASE_URL")
        or "http://localhost:3000"
    ).rstrip("/")

    if not (public_key and secret_key):
        print("[telemetry] LANGFUSE keys not set — skipping Langfuse export")
        return []

    import httpx

    try:
        httpx.get(f"{host}/api/public/health", timeout=3).raise_for_status()
    except httpx.HTTPError as exc:
        print(
            f"[telemetry] Langfuse not reachable at {host} ({exc.__class__.__name__})"
            " — skipping Langfuse export"
        )
        return []

    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
        OTLPSpanExporter,
    )
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    auth = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    exporter = OTLPSpanExporter(
        # OTLPSpanExporter uses this URL verbatim — the /v1/traces signal
        # path is REQUIRED here (Langfuse's OTLP route lives there).
        endpoint=f"{host}/api/public/otel/v1/traces",
        headers={
            "Authorization": f"Basic {auth}",
            # Langfuse v4: marks OTLP batches for the real-time native path.
            # Without it, v4 deployments can delay the data 10-15 minutes.
            "x-langfuse-ingestion-version": "4",
        },
    )
    print(f"[telemetry] Langfuse OTLP export -> {host}/api/public/otel")
    return [BatchSpanProcessor(exporter)]


def init_sentry() -> None:
    """Initialize Sentry/GlitchTip for exception tracking, OTel-safe.

    Uses only the standard SDK init so Sentry never claims or overrides the
    global OpenTelemetry TracerProvider owned by Logfire.
    """
    dsn = os.getenv("SENTRY_DSN", "")
    if not dsn:
        print("[telemetry] SENTRY_DSN not set — skipping Sentry/GlitchTip")
        return

    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        traces_sample_rate=1.0,
        environment=os.getenv("ENVIRONMENT", "dev"),
        release="sovereign-ai-observability-demo@0.1.0",
    )
    print("[telemetry] Sentry/GlitchTip exception tracking enabled")


def setup_telemetry() -> None:
    """Configure Logfire/OTel -> Langfuse and Sentry/GlitchTip."""
    if os.getenv("TELEMETRY_ENABLED", "true").lower() == "false":
        logfire.configure(send_to_logfire=False)
        print("[telemetry] disabled via TELEMETRY_ENABLED=false")
        return

    init_sentry()

    logfire.configure(
        send_to_logfire=False,
        additional_span_processors=_langfuse_span_processor(),
        # Keep session/trace ids visible in Langfuse instead of [Scrubbed].
        scrubbing=False,
        console=logfire.ConsoleOptions(
            min_log_level="warning",
        ),
    )

    # Instrument Pydantic AI agents: every model request, tool call, and
    # validation becomes an OTel span streamed to Langfuse.
    try:
        logfire.instrument_pydantic_ai()
    except AttributeError:  # older logfire
        from pydantic_ai import Agent

        Agent.instrument_all()

    print("[telemetry] Logfire/OTel configured (send_to_logfire=False)")
