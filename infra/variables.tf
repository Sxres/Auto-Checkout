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

variable "gpu_zone" {
  type        = string
  default     = "us-central1-c"
  description = "Zone for the GPU Compute Engine VM (must offer the gpu_machine_type / nvidia-l4, e.g. northamerica-northeast1-b/c or us-central1-a/b/c)."
}

variable "gpu_machine_type" {
  type        = string
  default     = "g2-standard-4"
  description = "G2 machine for the L4 (an L4 attaches only to G2). g2-standard-8 doubles vCPUs and RAM, so retrain data loading runs faster (#16); stock permitting."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "CIDR blocks allowed to reach the GPU box on TCP 8000 and 22 (team IPs, e.g. [\"1.2.3.4/32\"])."

  validation {
    condition     = length(var.allowed_cidrs) > 0
    error_message = "Set allowed_cidrs in infra/terraform.tfvars to at least one CIDR block (e.g. [\"<your-ip>/32\"])."
  }
}

variable "gpu_image" {
  type        = string
  default     = ""
  description = "Optional override for the GPU container image. Defaults to <region>-docker.pkg.dev/<project_id>/auto-checkout/gpu:latest."
}

variable "gpu_idle_minutes" {
  type        = number
  default     = 60
  description = "Stop the GPU VM after this many consecutive minutes below 5% average CPU and GPU utilization."
}

variable "billing_account_id" {
  type        = string
  default     = ""
  description = "Optional billing account (XXXXXX-XXXXXX-XXXXXX, from `gcloud billing accounts list`). When set, a monthly project budget emails the billing admins at 50/90/100% of monthly_budget_amount."
}

variable "monthly_budget_amount" {
  type        = number
  default     = 50
  description = "Monthly project budget for the alert emails. The GPU box alone is ~US$0.71/h while running (~US$515/month if never stopped)."
}

variable "budget_currency" {
  type        = string
  default     = "USD"
  description = "ISO 4217 currency for the budget; use your billing account's currency (e.g. USD, CAD)."
}