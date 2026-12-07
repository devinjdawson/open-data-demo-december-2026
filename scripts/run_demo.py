"""Trigger all three demo scenarios sequentially.

Usage:
    uvicorn app.main:app --port 8000     # terminal 1
    python scripts/run_demo.py           # terminal 2

Options:
    --base-url URL       default http://localhost:8000
    --scenario NAME      one of: infra-error | mcp-id-bug | healthy | all
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx

BANNER = "=" * 72


def run_scenario(client: httpx.Client, name: str, path: str, description: str) -> None:
    print(f"\n{BANNER}\n>> Scenario {name}: {description}\n{BANNER}")
    try:
        resp = client.post(path, timeout=60)
    except httpx.HTTPError as exc:
        print(f"   request failed: {exc}")
        return

    print(f"   HTTP {resp.status_code}")
    try:
        print(json.dumps(resp.json(), indent=2)[:2000])
    except json.JSONDecodeError:
        print(resp.text[:500])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument(
        "--scenario",
        default="all",
        choices=["infra-error", "mcp-id-bug", "healthy", "all"],
    )
    args = parser.parse_args()

    scenarios = [
        ("infra-error", "/demo/infra-error",
         "unhandled PostgreSQL exception -> watch GlitchTip/Sentry"),
        ("mcp-id-bug", "/demo/mcp-id-bug",
         "tool returns raw FKs, no crash -> watch the Langfuse tool span"),
        ("healthy", "/demo/healthy",
         "fixed tool, clean structured output -> Langfuse before/after"),
    ]
    if args.scenario != "all":
        scenarios = [s for s in scenarios if s[0] == args.scenario]

    with httpx.Client(base_url=args.base_url) as client:
        try:
            info = client.get("/", timeout=10).json()
            print(f"Connected to: {info.get('demo')} @ {args.base_url}")
        except httpx.HTTPError as exc:
            print(f"Cannot reach {args.base_url}: {exc}")
            print("Start the server first:  uvicorn app.main:app --port 8000")
            return 1

        for name, path, description in scenarios:
            run_scenario(client, name, path, description)

    print(f"\n{BANNER}\nDone. Check your self-hosted dashboards:\n"
          "  - GlitchTip/Sentry: the ConnectionError from scenario infra-error\n"
          "  - Langfuse: traces for demo.mcp_id_bug vs demo.healthy — compare\n"
          "    the lookup_entity_profile tool-call payloads.\n" + BANNER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
