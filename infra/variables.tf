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
  description = "Zone for the L4 training VM (must offer the gpu_machine_type / nvidia-l4, e.g. us-central1-a/b/c)."
}

variable "gpu_machine_type" {
  type        = string
  default     = "g2-standard-4"
  description = "G2 machine for the L4 training VM (an L4 attaches only to G2). g2-standard-8 doubles vCPUs and RAM, so retrain data loading runs faster (#16); stock permitting."
}

variable "recognize_zone" {
  type        = string
  default     = "us-central1-a"
  description = "Zone for the CPU recognition VM. Must be in the same region as the static IP (var.region)."
}

variable "recognize_machine_type" {
  type        = string
  default     = "c3-standard-8"
  description = "Recognition VM machine. c3-standard-8 ran YOLO11s at about 20 fps on CPU (#28); one kiosk needs 11-15."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "CIDR blocks allowed to reach the VMs on TCP 8000 and 22 (team IPs, e.g. [\"1.2.3.4/32\"])."

  validation {
    condition     = length(var.allowed_cidrs) > 0
    error_message = "Set allowed_cidrs in infra/terraform.tfvars to at least one CIDR block (e.g. [\"<your-ip>/32\"])."
  }
}

variable "gpu_image" {
  type        = string
  default     = ""
  description = "Optional override for the container image both VMs run. Defaults to <region>-docker.pkg.dev/<project_id>/auto-checkout/gpu:latest."
}

variable "gpu_idle_minutes" {
  type        = number
  default     = 15
  description = "Stop the recognition VM after this many minutes with no product detected. The training VM powers off after each run."
}

variable "billing_account_id" {
  type        = string
  default     = ""
  description = "Optional billing account (XXXXXX-XXXXXX-XXXXXX, from `gcloud billing accounts list`). When set, a monthly project budget emails the billing admins at 50/90/100% of monthly_budget_amount."
}

variable "monthly_budget_amount" {
  type        = number
  default     = 50
  description = "Monthly project budget for the alert emails. The recognition VM is ~US$0.40/h while running; the L4 training VM ~US$0.71/h, only during a retrain."
}

variable "budget_currency" {
  type        = string
  default     = "USD"
  description = "ISO 4217 currency for the budget; use your billing account's currency (e.g. USD, CAD)."
}