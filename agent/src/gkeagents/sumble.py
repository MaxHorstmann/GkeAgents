"""Minimal Sumble REST client (POST /v9/organizations) with up-front cost estimation."""
from __future__ import annotations

from typing import Any

import httpx

from .budget import CreditBudget

BASE_URL = "https://api.sumble.com/v9"
# Free attributes per Sumble docs; every other attribute costs 1 credit per organization.
FREE_ATTRIBUTES = {"id", "name", "slug", "url", "sumble_url", "linkedin_url", "account_status"}
# Revenue / total-employee-count attributes are bundled and plan-gated; keep them out of v1.
UNSUPPORTED_PREFIXES = ("revenue", "total_employees")
MAX_LIMIT = 100


class SumbleError(Exception):
    pass


def estimate_cost(n_orgs: int, attributes: list[str], entities: list[dict[str, Any]]) -> int:
    """Upper bound: n_orgs * (1 base + paid attributes + requested metrics per entity)."""
    paid = [a for a in attributes if a not in FREE_ATTRIBUTES]
    per_org = 1 + len(paid)
    for e in entities:
        metrics = e.get("metrics")
        if not isinstance(metrics, list) or not metrics:
            raise SumbleError("entities must list explicit metrics (not 'all') so cost is known")
        if e.get("granularity") == "exploded":
            raise SumbleError("exploded technology categories multiply cost; not supported")
        per_org += len(metrics)
    return n_orgs * per_org


class SumbleClient:
    def __init__(self, api_key: str, budget: CreditBudget, transport: httpx.BaseTransport | None = None):
        self._budget = budget
        self._http = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=65.0,  # Sumble requests can run 55s; a client that disconnects earlier is still charged
            transport=transport,
        )

    def organizations(
        self,
        *,
        query: str | None = None,
        names: list[str] | None = None,
        attributes: list[str],
        entities: list[dict[str, Any]] | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        if bool(query) == bool(names):
            raise SumbleError("provide exactly one of query or names")
        if any(a.startswith(UNSUPPORTED_PREFIXES) for a in attributes) or "all" in attributes:
            raise SumbleError("revenue/employee-detail/'all' attributes are not supported")
        entities = entities or []
        limit = min(limit, MAX_LIMIT)
        n = limit if query else len(names or [])
        self._budget.check(estimate_cost(n, attributes, entities), "organizations request")

        body: dict[str, Any] = {"select": {"attributes": attributes, "entities": entities}}
        if query:
            body["filter"] = {"query": query}
            body["limit"] = limit
        else:
            body["organizations"] = [{"name": n_} for n_ in names or []]

        resp = self._http.post("/organizations", json=body)
        if resp.status_code == 402:
            raise SumbleError("Sumble reports insufficient credits or plan does not allow this request")
        if resp.status_code >= 400:
            raise SumbleError(f"Sumble API error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        self._budget.record(int(data.get("credits_used", 0)))
        return data


def flatten_organizations(data: dict[str, Any]) -> list[dict[str, Any]]:
    """One flat row per organization: attributes plus entity metrics as `<term>__<metric>` columns."""
    rows = []
    for org in data.get("organizations", []):
        row = dict(org.get("attributes") or {})
        for ent in org.get("entities") or []:
            term = ent.get("term") or ent.get("type", "entity")
            for k, v in ent.items():
                if k in ("type", "term", "granularity", "since", "components") or k.endswith("_url"):
                    continue
                row[f"{term}__{k}"] = v
        if row:
            rows.append(row)
    return rows
