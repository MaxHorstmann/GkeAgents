#!/usr/bin/env bash
# One-time bootstrap. Run in Google Cloud Shell (https://shell.cloud.google.com), NOT locally.
# Creates the GCP project, links billing, creates the OpenTofu state bucket, and sets up
# keyless GitHub Actions auth (Workload Identity Federation) with a deployer service account.
# After this, everything else is applied by GitHub Actions.
#
# Usage:
#   PROJECT_ID=my-gke-agents BILLING_ACCOUNT_ID=XXXXXX-XXXXXX-XXXXXX ./bootstrap.sh
# Optional: ORG_ID or FOLDER_ID (omit for a standalone project), REGION, GITHUB_REPO.
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID (globally unique, e.g. gke-agents-<suffix>)}"
: "${BILLING_ACCOUNT_ID:?set BILLING_ACCOUNT_ID (gcloud billing accounts list)}"
REGION="${REGION:-us-central1}"
GITHUB_REPO="${GITHUB_REPO:-MaxHorstmann/GkeAgents}"
STATE_BUCKET="${PROJECT_ID}-tfstate"
SA_NAME="tofu-deployer"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
POOL="github"
PROVIDER="github-actions"

parent_args=()
[[ -n "${ORG_ID:-}" ]] && parent_args+=(--organization="$ORG_ID")
[[ -n "${FOLDER_ID:-}" ]] && parent_args+=(--folder="$FOLDER_ID")

echo ">> Creating project $PROJECT_ID"
gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1 || \
  gcloud projects create "$PROJECT_ID" "${parent_args[@]}"

echo ">> Linking billing"
gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT_ID"

echo ">> Enabling bootstrap APIs"
gcloud services enable --project="$PROJECT_ID" \
  cloudresourcemanager.googleapis.com serviceusage.googleapis.com iam.googleapis.com \
  iamcredentials.googleapis.com sts.googleapis.com storage.googleapis.com cloudbilling.googleapis.com

echo ">> State bucket gs://$STATE_BUCKET"
gcloud storage buckets describe "gs://$STATE_BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$STATE_BUCKET" --project="$PROJECT_ID" \
    --location="$REGION" --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$STATE_BUCKET" --versioning

echo ">> Deployer service account"
gcloud iam service-accounts describe "$SA_EMAIL" --project="$PROJECT_ID" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --project="$PROJECT_ID" \
    --display-name="OpenTofu deployer (GitHub Actions)"
# Owner on a dedicated, single-purpose project: OpenTofu must manage IAM, GKE, networking, etc.
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$SA_EMAIL" --role="roles/owner" --condition=None >/dev/null

echo ">> Workload Identity Federation for GitHub"
gcloud iam workload-identity-pools describe "$POOL" --project="$PROJECT_ID" --location=global >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools create "$POOL" --project="$PROJECT_ID" --location=global \
    --display-name="GitHub"
gcloud iam workload-identity-pools providers describe "$PROVIDER" --project="$PROJECT_ID" \
  --location=global --workload-identity-pool="$POOL" >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" --project="$PROJECT_ID" \
    --location=global --workload-identity-pool="$POOL" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition="assertion.repository == '${GITHUB_REPO}'"

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" --project="$PROJECT_ID" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${GITHUB_REPO}" >/dev/null

WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"

cat <<EOF

=== Done. Set these as GitHub *repository variables* (not secrets; none are sensitive) ===
GCP_PROJECT_ID=$PROJECT_ID
GCP_REGION=$REGION
GCP_WIF_PROVIDER=$WIF_PROVIDER
GCP_DEPLOYER_SA=$SA_EMAIL
TFSTATE_BUCKET=$STATE_BUCKET
EOF
