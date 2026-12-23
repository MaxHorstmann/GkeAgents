# agent/

Claude Agent SDK orchestrator. Claude gets three in-process tools and **no built-ins** (no Bash/Read/Write on the host):

| Tool | What it does |
|---|---|
| `sumble_organizations` | Sumble REST `POST /v9/organizations`, result stored as a dataset. Estimates cost first and refuses past the per-run credit budget. |
| `run_duckdb` | Copies datasets into an Agent Sandbox pod and runs model-written DuckDB SQL there. DuckDB is locked down (no file/network access) before the SQL runs. |
| `credits_remaining` | Budget check. |

The Sumble key lives only in the orchestrator process. The sandbox receives data files, never credentials.

## Run (needs `./local/up.sh` first)
```
cd agent && uv sync
export ANTHROPIC_API_KEY=...            # your own shell; never commit
uv run gkeagents --fixture "Which industries have the most headcount in the account list?"
export SUMBLE_API_KEY=...               # real data; each run is capped by --credit-budget (default 100)
uv run gkeagents "Software companies using Databricks, ranked by data hiring" --credit-budget 50
```
Caps per run: `--credit-budget` (Sumble credits), `--max-usd` (Claude spend, default $1), `--max-turns`.

## Test
```
uv run pytest                 # unit tests: Sumble client (mock HTTP), budget, tools (fake kubectl)
uv run pytest -m integration  # real kind sandbox, incl. DuckDB lockdown check
```

## Not verified
The live Claude call has not been run (no API key was available while building). The Sumble response shape for `entities`
is inferred from the docs; check `flatten_organizations` against a real response.
