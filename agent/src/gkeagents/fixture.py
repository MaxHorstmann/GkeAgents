"""Offline stand-in for the Sumble client so the whole pipeline runs without credits or a key."""
from typing import Any

_ORGS = [
    ("Acme Corp", "Manufacturing", 5200, 41), ("Globex", "Logistics", 1800, 12),
    ("Initech", "Software", 420, 25), ("Umbrella", "Biotech", 9100, 3),
    ("Hooli", "Software", 15000, 88), ("Stark Industries", "Manufacturing", 12000, 30),
    ("Wayne Enterprises", "Finance", 7000, 19), ("Wonka", "Food", 800, 0),
]


class FixtureSumble:
    def __init__(self, budget):
        self._budget = budget

    def organizations(self, *, query=None, names=None, attributes, entities=None, limit=25) -> dict[str, Any]:
        entities = entities or []
        orgs = []
        for i, (name, industry, emp, jobs) in enumerate(_ORGS[:limit]):
            attrs = {a: {"id": i, "name": name, "industry": industry, "employee_count": emp}.get(a)
                     for a in attributes}
            ents = [{"type": e["type"], "term": e["term"], **{m: jobs for m in e["metrics"]}} for e in entities]
            orgs.append({"input": {}, "attributes": attrs, "entities": ents})
        return {"credits_used": 0, "credits_remaining": self._budget.remaining,
                "organizations": orgs, "matched_count": len(orgs), "total": len(orgs)}
