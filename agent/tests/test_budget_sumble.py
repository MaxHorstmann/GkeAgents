import httpx
import pytest

from gkeagents.budget import BudgetExceeded, CreditBudget
from gkeagents.sumble import SumbleClient, SumbleError, estimate_cost, flatten_organizations


def client(handler, limit=100):
    budget = CreditBudget(limit)
    return SumbleClient("k", budget, transport=httpx.MockTransport(handler)), budget


def test_estimate_cost():
    # 10 orgs * (1 base + 2 paid attrs [industry, employee_count] + 2 metrics) ; name is free
    ents = [{"type": "technology", "term": "python", "metrics": ["job_post_count", "people_count"]}]
    assert estimate_cost(10, ["name", "industry", "employee_count"], ents) == 50


def test_estimate_rejects_unbounded_metrics():
    with pytest.raises(SumbleError):
        estimate_cost(1, ["name"], [{"type": "technology", "term": "x", "metrics": "all"}])
    with pytest.raises(SumbleError):
        estimate_cost(1, ["name"], [{"type": "technology_category", "term": "x", "metrics": ["a"],
                                     "granularity": "exploded"}])


def test_budget_blocks_before_any_http_call():
    calls = []
    c, _ = client(lambda r: calls.append(r) or httpx.Response(200, json={}), limit=5)
    with pytest.raises(BudgetExceeded):
        c.organizations(query="technology EQ 'x'", attributes=["name", "industry"], limit=25)
    assert calls == []


def test_search_request_shape_auth_and_spend_recorded():
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["body"] = req.read().decode()
        return httpx.Response(200, json={"credits_used": 4, "credits_remaining": 96, "organizations": []})

    c, budget = client(handler)
    c.organizations(query="technology EQ 'python'", attributes=["name", "industry"], limit=2)
    assert seen["auth"] == "Bearer k"
    import json
    body = json.loads(seen["body"])
    assert body["filter"] == {"query": "technology EQ 'python'"} and body["limit"] == 2
    assert body["select"]["attributes"] == ["name", "industry"]
    assert budget.spent == 4


def test_match_mode_and_validation():
    c, _ = client(lambda r: httpx.Response(200, json={"credits_used": 0, "organizations": []}))
    c.organizations(names=["Acme"], attributes=["name"])
    with pytest.raises(SumbleError):
        c.organizations(attributes=["name"])  # neither query nor names
    with pytest.raises(SumbleError):
        c.organizations(query="x", names=["y"], attributes=["name"])  # both
    with pytest.raises(SumbleError):
        c.organizations(query="x", attributes=["revenue"])  # plan-gated, unsupported


@pytest.mark.parametrize("status", [402, 500])
def test_errors_surface_without_charging(status):
    c, budget = client(lambda r: httpx.Response(status, text="nope"))
    with pytest.raises(SumbleError):
        c.organizations(query="x", attributes=["name"], limit=1)
    assert budget.spent == 0


def test_flatten():
    data = {"organizations": [
        {"input": {}, "attributes": {"name": "A", "industry": "SW"},
         "entities": [{"type": "technology", "term": "python", "job_post_count": 7,
                       "job_post_count_url": "http://x"}]},
        {"input": {}, "attributes": {}, "entities": []},  # unmatched: dropped
    ]}
    assert flatten_organizations(data) == [{"name": "A", "industry": "SW", "python__job_post_count": 7}]
