"""Agent SDK custom tools. The model sees only these; the Sumble key never enters the sandbox."""
from __future__ import annotations

import asyncio
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from claude_agent_sdk import create_sdk_mcp_server, tool

from .budget import BudgetExceeded, CreditBudget
from .sandbox import Sandbox, SandboxError
from .sumble import SumbleError, flatten_organizations

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
SERVER_NAME = "gke"


def _text(msg: str, error: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": msg}]}
    if error:
        out["is_error"] = True
    return out


class State:
    """Per-run state: fetched datasets and a lazily created, reused sandbox."""

    def __init__(self, sumble, budget: CreditBudget, sandbox_factory: Callable[[], Sandbox]):
        self.sumble = sumble
        self.budget = budget
        self.datasets: dict[str, list[dict]] = {}
        self._sandbox_factory = sandbox_factory
        self._sandbox: Sandbox | None = None
        self._tmp = tempfile.TemporaryDirectory()

    def sandbox(self) -> Sandbox:
        if self._sandbox is None:
            sb = self._sandbox_factory()
            try:
                sb.__enter__()
            except BaseException:
                sb.close()  # delete a half-created pod; do not cache a sandbox that never became ready
                raise
            self._sandbox = sb
        return self._sandbox

    def close(self) -> None:
        if self._sandbox is not None:
            self._sandbox.close()
        self._tmp.cleanup()


def build_tools(state: State):
    @tool("credits_remaining", "How many Sumble credits are left in this run's budget.", {})
    async def credits_remaining(args: dict[str, Any]) -> dict[str, Any]:
        b = state.budget
        return _text(f"{b.remaining} of {b.limit} credits remaining ({b.spent} spent)")

    @tool(
        "sumble_organizations",
        "Search Sumble for organizations (by `query` filter) or look up named ones (`names`), and store the "
        "result as a dataset you can analyse with run_duckdb. Costs credits: 1 per organization plus 1 per paid "
        "attribute and per requested metric; id, name, slug, url, sumble_url, linkedin_url are free. Keep requests "
        "small. Filter example: \"technology EQ 'databricks' AND industry EQ 'Software'\".",
        {
            "type": "object",
            "properties": {
                "dataset": {"type": "string", "description": "Name for the stored table, lowercase snake_case"},
                "query": {"type": "string", "description": "Sumble advanced query filter (search mode)"},
                "names": {"type": "array", "items": {"type": "string"}, "description": "Org names (match mode)"},
                "attributes": {"type": "array", "items": {"type": "string"},
                               "description": "e.g. name, industry, employee_count, headquarters_country"},
                "technology_metrics": {
                    "type": "array",
                    "items": {"type": "object", "properties": {
                        "term": {"type": "string", "description": "technology slug, e.g. python"},
                        "metrics": {"type": "array", "items": {"type": "string"},
                                    "description": "e.g. job_post_count, people_count, team_count"}},
                        "required": ["term", "metrics"]},
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["dataset", "attributes"],
        },
    )
    async def sumble_organizations(args: dict[str, Any]) -> dict[str, Any]:
        name = args["dataset"]
        if not NAME_RE.match(name):
            return _text("dataset must be lowercase snake_case, starting with a letter", True)
        entities = [{"type": "technology", "term": t["term"], "metrics": t["metrics"]}
                    for t in args.get("technology_metrics") or []]
        try:
            data = await asyncio.to_thread(
                state.sumble.organizations,
                query=args.get("query"), names=args.get("names"), attributes=args["attributes"],
                entities=entities, limit=args.get("limit", 25))
        except (SumbleError, BudgetExceeded) as e:
            return _text(str(e), True)
        rows = flatten_organizations(data)
        state.datasets[name] = rows
        cols = sorted({k for r in rows for k in r})
        return _text(json.dumps({
            "dataset": name, "rows": len(rows), "columns": cols, "sample": rows[:3],
            "credits_remaining": state.budget.remaining}, default=str))

    @tool(
        "run_duckdb",
        "Run read-only DuckDB SQL over the datasets you have stored (each is a table named after the dataset). "
        "Runs in an isolated sandbox with no network or file access. Returns up to 200 rows.",
        {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
    )
    async def run_duckdb(args: dict[str, Any]) -> dict[str, Any]:
        if not state.datasets:
            return _text("No datasets yet. Call sumble_organizations first.", True)
        try:
            def work():
                return state.sandbox().run_sql(args["sql"], state.datasets, Path(state._tmp.name))

            result = await asyncio.to_thread(work)
        except SandboxError as e:
            return _text(f"SQL failed: {e}", True)
        return _text(json.dumps(result))

    return [credits_remaining, sumble_organizations, run_duckdb]


def build_server(state: State):
    return create_sdk_mcp_server(name=SERVER_NAME, version="0.1.0", tools=build_tools(state))


ALLOWED_TOOLS = [f"mcp__{SERVER_NAME}__{t}" for t in ("credits_remaining", "sumble_organizations", "run_duckdb")]
