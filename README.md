# GkeAgents
Just messing around with agents on GKE

## Local (kind)
Prereqs: Docker, `kind`, `kubectl`.

```
./local/up.sh     # kind cluster "gkeagents" + Agent Sandbox controller + DuckDB sandbox image
./local/demo.sh   # create a Sandbox, copy a CSV in, run a DuckDB query inside it, delete it
./local/down.sh   # delete the cluster
```

The sandbox runs as non-root with a read-only root filesystem, no service-account token and resource limits.
kind has no gVisor, so isolation here is plain container isolation. The GKE setup adds a gVisor pool.
Sumble data is meant to be fetched by the orchestrator (which holds the API key) and copied into the sandbox, not fetched inside it.
