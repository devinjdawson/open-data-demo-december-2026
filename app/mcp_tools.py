"""Simulated MCP-style tool functions (buggy vs. fixed).

The demo's "logic bug": a tool that returns raw unresolved database
foreign keys instead of resolved, human-readable entity data. This never
raises a Python exception — Sentry/GlitchTip stays silent — which is
exactly why LLM-level tracing (Langfuse) is required. The failure is only
visible in the tool-call span payload.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

# --- Simulated backing store -------------------------------------------------

@dataclass(frozen=True)
class EntityRecord:
    entity_uuid: str
    name: str
    wins: int
    losses: int
    finishes: int
    avg_round_time: float


# Deterministic UUIDs so Langfuse traces look identical across runs.
_ENTITY_DB: dict[str, EntityRecord] = {
    "jon jones": EntityRecord(
        entity_uuid="8f14e45f-ceea-467a-a012-bb9f0f895fb9",
        name="Jon Jones",
        wins=27,
        losses=1,
        finishes=20,
        avg_round_time=742.5,
    ),
    "stipe miocic": EntityRecord(
        entity_uuid="c9f0f895-fb98-4b91-a63d-0a1b2c3d4e5f",
        name="Stipe Miocic",
        wins=20,
        losses=4,
        finishes=15,
        avg_round_time=801.2,
    ),
}


def get_or_create_fk(name: str) -> str:
    """Simulate an ORM that only hands back the FK, not the joined row."""
    record = _ENTITY_DB.get(name.strip().lower())
    return record.entity_uuid if record else str(uuid.uuid4())


# --- The tool, with the bug toggled ------------------------------------------

def lookup_entity_profile(name: str, *, resolve_names: bool = False) -> dict:
    """Look up an entity's performance profile by name.

    Args:
        name: Human-readable entity name, e.g. "Jon Jones".
        resolve_names: When False (the bug), returns only raw database
            foreign keys with ``status: UNRESOLVED_FK``. When True (the
            fix), resolves the FK join and returns the full profile.
    """
    record = _ENTITY_DB.get(name.strip().lower())

    if not resolve_names:
        # THE BUG: the join was never executed, so the model receives an
        # opaque identifier instead of usable data. No exception is raised.
        return {
            "entity_uuid": record.entity_uuid if record else get_or_create_fk(name),
            "name": None,
            "stats": None,
            "status": "UNRESOLVED_FK",
        }

    # THE FIX: resolved, structured, human-readable payload.
    if record is None:
        return {"name": name, "stats": None, "status": "NOT_FOUND"}
    return {
        "name": record.name,
        "stats": {
            "wins": record.wins,
            "losses": record.losses,
            "finishes": record.finishes,
            "avg_round_time_seconds": record.avg_round_time,
        },
        "status": "OK",
    }
