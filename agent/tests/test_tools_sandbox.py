import json
from pathlib import Path

import pytest

from gkeagents.budget import CreditBudget
from gkeagents.fixture import FixtureSumble
from gkeagents.sandbox import ExecResult, Sandbox, SandboxError
from gkeagents.tools import State, build_tools


class FakeRunner:
    """Records kubectl calls; exec of runner.py returns canned output."""

    def __init__(self, exec_out=None, fail_exec=None):
        self.calls, self.exec_out, self.fail_exec = [], exec_out, fail_exec

    def __call__(self, argv, stdin, timeout):
        self.calls.append((list(argv), stdin))
        if any(a.endswith("runner.py") for a in argv) and "exec" in argv:
            if self.fail_exec:
                return ExecResult(1, "", f"Traceback...\n{self.fail_exec}")
            return ExecResult(0, json.dumps(self.exec_out), "")
        return ExecResult(0, "", "")


def make_state(runner):
    budget = CreditBudget(100)
    return State(FixtureSumble(budget), budget, lambda: Sandbox(runner=runner)), runner


def tool_by_name(tools, name):
    return next(t for t in tools if t.name == name)


def text(result):
    return result["content"][0]["text"]


async def test_fetch_then_sql_happy_path():
    out = {"columns": ["n"], "rows": [[8]], "truncated": False}
    state, runner = make_state(FakeRunner(exec_out=out))
    tools = build_tools(state)
    r = await tool_by_name(tools, "sumble_organizations").handler(
        {"dataset": "orgs", "query": "x", "attributes": ["name", "industry"], "limit": 8})
    assert "is_error" not in r
    assert json.loads(text(r))["rows"] == 8
    r = await tool_by_name(tools, "run_duckdb").handler({"sql": "select count(*) n from orgs"})
    assert json.loads(text(r)) == out
    argvs = [c[0] for c in runner.calls]
    assert any("apply" in a for a in argvs)                       # sandbox created
    assert any(a[-1].endswith("/work/data/orgs.json") or "orgs.json" in a[-1] for a in argvs)
    state.close()
    assert any("delete" in c[0] for c in runner.calls)           # and cleaned up


async def test_sql_error_is_returned_to_model_not_raised():
    state, _ = make_state(FakeRunner(fail_exec="Catalog Error: Table x does not exist"))
    state.datasets["orgs"] = [{"a": 1}]
    r = await tool_by_name(build_tools(state), "run_duckdb").handler({"sql": "select * from x"})
    assert r["is_error"] and "Catalog Error" in text(r)
    assert "Traceback" not in text(r)


async def test_sql_without_data_and_bad_dataset_name():
    state, _ = make_state(FakeRunner())
    tools = build_tools(state)
    assert (await tool_by_name(tools, "run_duckdb").handler({"sql": "select 1"}))["is_error"]
    r = await tool_by_name(tools, "sumble_organizations").handler(
        {"dataset": "Bad-Name; DROP", "query": "x", "attributes": ["name"]})
    assert r["is_error"]


async def test_budget_exhaustion_is_an_error_result():
    budget = CreditBudget(1)

    class Pricey(FixtureSumble):
        def organizations(self, **kw):
            from gkeagents.sumble import estimate_cost
            budget.check(estimate_cost(25, kw["attributes"], []), "x")

    state = State(Pricey(budget), budget, lambda: Sandbox(runner=FakeRunner()))
    r = await tool_by_name(build_tools(state), "sumble_organizations").handler(
        {"dataset": "o", "query": "x", "attributes": ["name", "industry"]})
    assert r["is_error"] and "budget" in text(r)


def test_sandbox_manifest_rename_and_cleanup_on_failed_ready():
    calls = []

    def runner(argv, stdin, timeout):
        calls.append(list(argv))
        return ExecResult(1 if "wait" in argv else 0, "", "timed out")

    sb = Sandbox(runner=runner)
    with pytest.raises(SandboxError):
        sb.__enter__()
    sb.close()  # `with` would not call __exit__ if __enter__ raised; close() must still clean up
    assert any("delete" in c for c in calls)


@pytest.mark.integration
async def test_real_kind_cluster_end_to_end(tmp_path: Path):
    budget = CreditBudget(100)
    state = State(FixtureSumble(budget), budget, lambda: Sandbox())
    try:
        tools = build_tools(state)
        await tool_by_name(tools, "sumble_organizations").handler(
            {"dataset": "orgs", "query": "x", "attributes": ["name", "industry", "employee_count"], "limit": 8})
        r = await tool_by_name(tools, "run_duckdb").handler(
            {"sql": "select industry, sum(employee_count) as emp from orgs group by 1 order by 2 desc"})
        data = json.loads(text(r))
        assert data["columns"] == ["industry", "emp"] and data["rows"][0] == ["Manufacturing", 17200]
        # lockdown: model-written SQL cannot read files in the sandbox
        r = await tool_by_name(tools, "run_duckdb").handler({"sql": "select * from read_text('/etc/passwd')"})
        assert r["is_error"]
    finally:
        state.close()


async def test_failed_sandbox_start_is_cleaned_up_and_reported():
    calls = []

    def runner(argv, stdin, timeout):
        calls.append(list(argv))
        return ExecResult(1 if "wait" in argv else 0, "", "timed out waiting")

    budget = CreditBudget(10)
    state = State(FixtureSumble(budget), budget, lambda: Sandbox(runner=runner))
    state.datasets["orgs"] = [{"a": 1}]
    r = await tool_by_name(build_tools(state), "run_duckdb").handler({"sql": "select 1"})
    assert r["is_error"] and "not ready" in text(r)
    assert any("delete" in c for c in calls)
    assert state._sandbox is None
