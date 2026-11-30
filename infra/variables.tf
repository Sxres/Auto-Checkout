variable "project_id" {
  type        = string
  description = "GCP project to deploy into."
}

variable "region" {
  type        = string
  default     = "us-central1"
  description = "Region for every resource. The bucket is single-region here so the Eventarc trigger can share its location."
}

variable "bucket_name" {
  type        = string
  description = "Globally unique GCS bucket name for captures, datasets, and models. Set in terraform.tfvars."
}

variable "cors_origins" {
  type        = list(string)
  default     = ["http://localhost:5173", "http://127.0.0.1:5173"]
  description = "Console origins allowed by the API (AVC_CORS_ORIGINS) and the bucket POST CORS."
}

variable "api_image" {
  type        = string
  description = "Capture API image in Artifact Registry. deploy.sh builds, pushes, and passes it."
}

variable "annotator_image" {
  type        = string
  description = "Annotator image in Artifact Registry. deploy.sh builds, pushes, and passes it."
}