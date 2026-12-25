# Google provider. Authentication is Application Default Credentials, from
# `gcloud auth application-default login`: Terraform only runs by hand.
# No credentials are ever written to these files.
provider "google" {
  project = var.project_id
  region  = var.region
}
