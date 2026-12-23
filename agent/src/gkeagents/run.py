"""CLI: gkeagents "top Databricks users in software" --credit-budget 100"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, ToolUseBlock, query

from .budget import CreditBudget
from .fixture import FixtureSumble
from .sandbox import Sandbox
from .sumble import SumbleClient
from .tools import ALLOWED_TOOLS, State, build_server

SYSTEM_PROMPT = """You are a sales-research analyst. Build short, factual account reports.

Workflow: fetch the organizations you need with sumble_organizations (small requests; you have a hard credit
budget), analyse them with run_duckdb SQL, then write the report in Markdown with a table of the key rows.
State clearly which numbers came from Sumble and which are your own computations. Never invent data: if a tool
fails or returns nothing, say so. Check credits_remaining before any second or larger request."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="gkeagents")
    p.add_argument("prompt")
    p.add_argument("--credit-budget", type=int, default=100, help="max Sumble credits this run may spend")
    p.add_argument("--max-usd", type=float, default=1.0, help="max Claude spend this run (client-side estimate)")
    p.add_argument("--max-turns", type=int, default=12)
    p.add_argument("--model", default=os.environ.get("GKEAGENTS_MODEL", "claude-opus-5-5"))
    p.add_argument("--fixture", action="store_true", help="use canned Sumble data (no key, no credits)")
    p.add_argument("--context", default="kind-gkeagents")
    p.add_argument("--out", type=Path, default=Path("reports"))
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    budget = CreditBudget(args.credit_budget)
    if args.fixture:
        sumble = FixtureSumble(budget)
    else:
        key = os.environ.get("SUMBLE_API_KEY")
        if not key:
            print("SUMBLE_API_KEY is not set (use --fixture for canned data)", file=sys.stderr)
            return 2
        sumble = SumbleClient(key, budget)
    state = State(sumble, budget, lambda: Sandbox(context=args.context))
    options = ClaudeAgentOptions(
        model=args.model,
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"gke": build_server(state)},
        tools=[],  # no built-in tools: no Bash/Read/Write on the host, only our three
        allowed_tools=ALLOWED_TOOLS,
        max_turns=args.max_turns,
        max_budget_usd=args.max_usd,
        setting_sources=[],
    )
    report = None
    try:
        async for msg in query(prompt=args.prompt, options=options):
            if isinstance(msg, AssistantMessage):
                for block in msg.content:
                    if isinstance(block, ToolUseBlock):
                        print(f"[tool] {block.name} {str(block.input)[:200]}", file=sys.stderr)
            elif isinstance(msg, ResultMessage):
                print(f"[done] turns={msg.num_turns} cost=${msg.total_cost_usd} "
                      f"sumble_credits={budget.spent}", file=sys.stderr)
                if msg.subtype == "success" and not msg.is_error:
                    report = msg.result
    finally:
        state.close()  # always delete the sandbox
    if not report:
        print("run did not produce a report", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"report-{time.strftime('%Y%m%d-%H%M%S')}.md"
    path.write_text(report)
    print(report)
    print(f"\nSaved to {path}", file=sys.stderr)
    return 0


def main() -> None:
    sys.exit(asyncio.run(run(parse_args())))
