#!/usr/bin/env bash
# Create a local kind cluster, install Agent Sandbox, and build/load the DuckDB sandbox image.
set -euo pipefail
cd "$(dirname "$0")"
AGENT_SANDBOX_VERSION="${AGENT_SANDBOX_VERSION:-v1.0.15}"

kind get clusters | grep -qx gkeagents || kind create cluster --config kind-config.yaml
kubectl config use-context kind-gkeagents >/dev/null

kubectl apply -f "https://github.com/kubernetes-sigs/agent-sandbox/releases/download/${AGENT_SANDBOX_VERSION}/sandbox.yaml"
kubectl -n agent-sandbox-system rollout status deploy/agent-sandbox-controller --timeout=180s

docker build -t duckdb-sandbox:local sandbox-image
kind load docker-image duckdb-sandbox:local --name gkeagents
echo "Ready. Run ./local/demo.sh"
