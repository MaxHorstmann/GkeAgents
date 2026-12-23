#!/usr/bin/env bash
# Create a Sandbox, copy a CSV in, run a DuckDB query inside it, then delete it.
set -euo pipefail
cd "$(dirname "$0")"
kubectl config use-context kind-gkeagents >/dev/null
trap 'kubectl delete -f manifests/sandbox.yaml --ignore-not-found --wait=false >/dev/null' EXIT

kubectl apply -f manifests/sandbox.yaml
kubectl wait --for=condition=Ready pod/duckdb-demo --timeout=120s

kubectl cp sample-data/accounts.csv duckdb-demo:/work/accounts.csv
kubectl exec duckdb-demo -- python -c "
import duckdb
print(duckdb.sql('''
  SELECT industry, count(*) AS orgs, sum(employees) AS headcount,
         count_if(uses_databricks) AS databricks
  FROM read_csv_auto('/work/accounts.csv')
  GROUP BY industry ORDER BY headcount DESC
'''))
"
