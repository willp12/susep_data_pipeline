# Workload Identity Federation (GitHub Actions → GCP, keyless) — Etapa 1c.
#
# Backs the GCP_WIF_PROVIDER secret of the two workflows that reach GCP. GitHub
# signs a token that says which repo, branch and workflow is running, and GCP lends
# that workflow a service account for an hour at a time:
#
#   insights.yml → bq-agent-readonly (any workflow of this repo may use it)
#   ingest.yml   → susep-ingest, which writes (this workflow and no other)
#
# The pool, the provider and the first binding were imported, not created.
#
# NOTE: a separate workload in this shared project owns its own WIF pool/provider;
# it is intentionally NOT managed here.

data "google_project" "this" {}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github-actions-pool"
  display_name              = "GitHub Actions"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-provider"
  display_name                       = "GitHub OIDC"

  # Restrict token minting to this repo AND the main branch: scheduled runs and
  # workflow_dispatch both execute on main, so no other ref needs GCP access.
  attribute_condition = "assertion.repository == 'willp12/susep_data_pipeline' && assertion.ref == 'refs/heads/main'"

  attribute_mapping = {
    "attribute.ref"        = "assertion.ref"
    "attribute.repository" = "assertion.repository"
    "attribute.workflow"   = "assertion.workflow" # its `name:`
    "google.subject"       = "assertion.sub"
  }

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Lets GitHub OIDC from this repo impersonate the read-only insights SA.
resource "google_service_account_iam_member" "agent_wif" {
  service_account_id = google_service_account.agent.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/github-actions-pool/attribute.repository/willp12/susep_data_pipeline"
}

# Lets ingest.yml impersonate the SA that writes. Bound to the workflow and not to
# the repo because insights.yml runs a model that reads the web, and nothing it
# reads may ever get as far as our tables. Renaming the workflow breaks this.
resource "google_service_account_iam_member" "ingest_wif" {
  service_account_id = google_service_account.ingest.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/github-actions-pool/attribute.workflow/ingest"
}

import {
  to = google_iam_workload_identity_pool.github
  id = "projects/${var.project_id}/locations/global/workloadIdentityPools/github-actions-pool"
}

import {
  to = google_iam_workload_identity_pool_provider.github
  id = "projects/${var.project_id}/locations/global/workloadIdentityPools/github-actions-pool/providers/github-provider"
}

import {
  to = google_service_account_iam_member.agent_wif
  id = "projects/${var.project_id}/serviceAccounts/${local.agent_sa_email} roles/iam.workloadIdentityUser principalSet://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/github-actions-pool/attribute.repository/willp12/susep_data_pipeline"
}
