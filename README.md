# GkeAgents

Claude Agent SDK agents on GKE Standard, running generated code in gVisor-isolated sandboxes
(Agent Sandbox), with Sumble as the data source for account-research reports.

**Rule: nothing is applied from a local machine.** Infra changes go through GitHub Actions.

## Layout
- `bootstrap/bootstrap.sh` — one-time, run in Cloud Shell: project, billing, state bucket, GitHub OIDC (WIF).
- `infra/` — OpenTofu: VPC/NAT, GKE Standard (system pool + gVisor sandbox pool), Artifact Registry,
  Secret Manager containers, reports bucket, orchestrator Workload Identity.
- `.github/workflows/infra.yml` — PR: `tofu plan` comment. Merge to `main`: `tofu apply` (via `prod` environment).

## First-time setup
1. In Cloud Shell: `PROJECT_ID=... BILLING_ACCOUNT_ID=... ./bootstrap/bootstrap.sh`
2. Set the printed values as GitHub repository variables.
3. Create a `prod` GitHub Environment with yourself as required reviewer.
4. Merge to `main` to create the cluster.
