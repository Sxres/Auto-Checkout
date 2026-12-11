# Auto Vision Checkout stack (issues #14 and #21, GCP): one GCS bucket, the capture API and
# #12 annotator on Cloud Run, and the Compute Engine L4 GPU box serving /recognize (and future
# #16 retrains).

terraform {
  required_version = ">= 1.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_project" "project" {}

# Reads (and provisions) the Google-managed Cloud Storage service account that publishes
# object events to Pub/Sub for Eventarc. On a brand-new project it may not exist yet — see
# infra/README.md for the one-time `gcloud beta services identity create` nudge.
data "google_storage_project_service_account" "gcs_account" {
  depends_on = [google_project_service.services]
}

resource "google_project_service" "services" {
  for_each = toset(concat([
    "run.googleapis.com",
    "storage.googleapis.com",
    "artifactregistry.googleapis.com",
    "pubsub.googleapis.com",
    "iamcredentials.googleapis.com",
    "compute.googleapis.com",
  ], var.billing_account_id != "" ? ["billingbudgets.googleapis.com"] : []))
  service            = each.value
  disable_on_destroy = false
}

# Captures and models outlive the stack (the SAM template's DeletionPolicy: Retain).
# Teardown keeps it: terraform state rm google_storage_bucket.capture, then destroy.
resource "google_storage_bucket" "capture" {
  name     = var.bucket_name
  location = var.region

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  cors {
    origin          = var.cors_origins
    method          = ["POST"]
    response_header = ["Content-Type"]
    max_age_seconds = 3000
  }

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.services]
}

resource "google_artifact_registry_repository" "images" {
  repository_id = "auto-checkout"
  location      = var.region
  format        = "DOCKER"

  depends_on = [google_project_service.services]
}

resource "google_service_account" "api" {
  account_id   = "avc-api"
  display_name = "Auto Checkout capture API"
}

resource "google_service_account" "annotator" {
  account_id   = "avc-annotator"
  display_name = "Auto Checkout annotator"
}

resource "google_service_account" "pubsub_push" {
  account_id   = "avc-pubsub-push"
  display_name = "Auto Checkout Pub/Sub push"
}

# The annotator's read role is split from list: GCS IAM conditions scope object reads, but
# list cannot be prefix-scoped (objectListPrefix works only in credential access boundaries).
resource "google_project_iam_custom_role" "object_reader" {
  role_id     = "avcObjectReader"
  title       = "AVC object reader"
  permissions = ["storage.objects.get"]
}

resource "google_project_iam_custom_role" "object_lister" {
  role_id     = "avcObjectLister"
  title       = "AVC object lister"
  permissions = ["storage.objects.list"]
}

resource "google_storage_bucket_iam_member" "api_read" {
  bucket = google_storage_bucket.capture.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.api.email}"
}

# Unconditional objectAdmin on the bucket: GCS IAM conditions proved unreliable for conditional
# overwrites (ifGenerationMatch) of catalog.json, and a custom create+update role still 403'd on
# overwrite. objectAdmin (create/update/delete/get/list) is the standard predefined role that
# reliably covers overwrites. The bucket is private and single-purpose, so this is acceptable.
resource "google_storage_bucket_iam_member" "api_write" {
  bucket = google_storage_bucket.capture.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.api.email}"
}

resource "google_storage_bucket_iam_member" "annotator_read" {
  bucket = google_storage_bucket.capture.name
  role   = google_project_iam_custom_role.object_reader.name
  member = "serviceAccount:${google_service_account.annotator.email}"

  condition {
    title      = "raw-and-captures"
    expression = <<-EOT
      resource.name.startsWith("projects/_/buckets/${var.bucket_name}/objects/raw/") ||
      resource.name.startsWith("projects/_/buckets/${var.bucket_name}/objects/captures/")
    EOT
  }
}

# Unconditional: list returns object names only, never data (see the custom roles above).
resource "google_storage_bucket_iam_member" "annotator_list" {
  bucket = google_storage_bucket.capture.name
  role   = google_project_iam_custom_role.object_lister.name
  member = "serviceAccount:${google_service_account.annotator.email}"
}

resource "google_storage_bucket_iam_member" "annotator_write" {
  bucket = google_storage_bucket.capture.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.annotator.email}"
}

# The API signs browser upload policies through IAM signBlob, using its own identity.
resource "google_service_account_iam_member" "api_signer" {
  service_account_id = google_service_account.api.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${google_service_account.api.email}"
}

# Pub/Sub mints OIDC tokens as avc-pubsub-push through its Google-managed service agent.
resource "google_service_account_iam_member" "pubsub_token_creator" {
  service_account_id = google_service_account.pubsub_push.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:service-${data.google_project.project.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
  depends_on         = [google_project_service.services]
}

# GCS publishes object events to Pub/Sub through this Google-managed service agent;
# Terraform does not grant it automatically. Right after the storage API is enabled the
# agent may not exist yet — if the first apply fails here, run it again.
resource "google_project_iam_member" "gcs_publisher" {
  project    = var.project_id
  role       = "roles/pubsub.publisher"
  member     = "serviceAccount:${data.google_storage_project_service_account.gcs_account.email_address}"
  depends_on = [google_project_service.services]
}

# Cloud Run pulls the private images through this Google-managed service agent.
resource "google_artifact_registry_repository_iam_member" "cloud_run_pull" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:service-${data.google_project.project.number}@serverless-robot-prod.iam.gserviceaccount.com"
}

resource "google_cloud_run_v2_service" "api" {
  name                = "avc-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.api.email
    timeout         = "60s"

    scaling {
      max_instance_count = 3
    }

    containers {
      image = var.api_image

      ports {
        container_port = 8080
      }

      env {
        name  = "AVC_STORE"
        value = "gs://${var.bucket_name}"
      }
      env {
        name  = "AVC_CORS_ORIGINS"
        value = join(",", var.cors_origins)
      }
      env {
        # POST /retrain starts this VM (#28)
        name  = "AVC_TRAIN_INSTANCE"
        value = "projects/${var.project_id}/zones/${var.gpu_zone}/instances/${google_compute_instance.gpu.name}"
      }

      resources {
        # Explicit request-based billing: Terraform defaults cpu_idle to false whenever
        # resources {} is set, which switches Cloud Run to instance-based billing (no free tier).
        cpu_idle = true
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }
    }
  }

  depends_on = [
    google_project_service.services,
    google_artifact_registry_repository_iam_member.cloud_run_pull,
  ]
}

resource "google_cloud_run_v2_service" "annotator" {
  name                = "avc-annotator"
  location            = var.region
  deletion_protection = false

  template {
    service_account = google_service_account.annotator.email
    # Matches Pub/Sub's 600s max ack deadline so a running annotation is never redelivered.
    timeout = "600s"
    # One annotation at a time: Cloud Run's filesystem is in-memory and counts against RAM,
    # and two concurrent torch runs would risk OOM.
    max_instance_request_concurrency = 1

    scaling {
      max_instance_count = 2
    }

    containers {
      image = var.annotator_image

      ports {
        container_port = 8080
      }

      env {
        name  = "ANNOTATOR_IMAGE"
        value = var.annotator_image
      }

      resources {
        # Request-based billing: only bill CPU while actively annotating a request.
        cpu_idle = true
        limits = {
          cpu    = "6"
          memory = "4Gi"
        }
      }
    }
  }

  depends_on = [
    google_project_service.services,
    google_artifact_registry_repository_iam_member.cloud_run_pull,
  ]
}

# The API is public (CORS is handled by the app, AVC_CORS_ORIGINS); the annotator is not.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "annotator_invoker" {
  name     = google_cloud_run_v2_service.annotator.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.pubsub_push.email}"
}

# A bucket notification publishes only raw/ uploads to Pub/Sub, and a direct push subscription
# invokes the annotator. The annotator writes captures/, which never matches raw/, so it cannot
# trigger itself. Using Pub/Sub push directly (instead of Eventarc) lets us set a 600s ack
# deadline — Eventarc's hidden subscription defaults to 10s, which causes duplicate deliveries
# while a ~1-2 min video is still annotating — and bound retries with a short retention window.
resource "google_pubsub_topic" "raw_uploads" {
  name       = "avc-raw-uploads"
  depends_on = [google_project_service.services]
}

resource "google_storage_notification" "raw_uploads" {
  bucket             = google_storage_bucket.capture.name
  topic              = google_pubsub_topic.raw_uploads.id
  payload_format     = "JSON_API_V1"
  event_types        = ["OBJECT_FINALIZE"]
  object_name_prefix = "raw/"

  depends_on = [google_project_iam_member.gcs_publisher]
}

resource "google_pubsub_subscription" "raw_uploads" {
  name  = "avc-raw-uploads"
  topic = google_pubsub_topic.raw_uploads.id

  # 600s is Pub/Sub's max ack deadline and matches the annotator timeout.
  ack_deadline_seconds = 600
  # Drop unacked messages after 30 min (enough to drain a bulk import, never a 7-day loop).
  message_retention_duration = "1800s"

  expiration_policy {
    ttl = ""
  }

  retry_policy {
    minimum_backoff = "60s"
    maximum_backoff = "600s"
  }

  push_config {
    push_endpoint = google_cloud_run_v2_service.annotator.uri

    oidc_token {
      service_account_email = google_service_account.pubsub_push.email
    }
  }

  depends_on = [
    google_cloud_run_v2_service_iam_member.annotator_invoker,
    google_service_account_iam_member.pubsub_token_creator,
    google_storage_notification.raw_uploads,
  ]
}

# ==============================================================================================
# Recognition VM (CPU, serves /recognize) and L4 training VM (runs one retrain per boot), #21/#28.
# Both run the same image (gpu.Dockerfile); its CUDA torch runs on CPU on the recognition VM.
# ==============================================================================================

locals {
  gpu_image  = var.gpu_image != "" ? var.gpu_image : "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}/gpu:latest"
  gpu_region = replace(var.recognize_zone, "/-[^-]+$/", "") # the static IP's region
}

data "google_compute_image" "debian" {
  project = "debian-cloud"
  family  = "debian-12"
}

# Ubuntu 22.04 Deep Learning Base GPU VM image (ships NVIDIA 580 driver and nvidia-container-toolkit;
# Docker itself is installed on first boot by train-startup.sh.tftpl).
# Resolved by family so the template holds no pinned image ID; boot_disk image changes are ignored after create.
data "google_compute_image" "dlvm" {
  project = "deeplearning-platform-release"
  family  = "common-cu129-ubuntu-2204-nvidia-580"
}

resource "google_service_account" "gpu" {
  account_id   = "avc-gpu"
  display_name = "Auto Checkout L4 training VM"
}

resource "google_service_account" "recognize" {
  account_id   = "avc-recognize"
  display_name = "Auto Checkout recognition VM"
}

# Read catalog.json and models/ (it hot-swaps on models/latest.json); it writes nothing.
resource "google_storage_bucket_iam_member" "recognize_read" {
  bucket = google_storage_bucket.capture.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.recognize.email}"
}

resource "google_artifact_registry_repository_iam_member" "recognize_pull" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.recognize.email}"
}

# Read catalog.json, captures/, raw/, datasets/, and models/.
resource "google_storage_bucket_iam_member" "gpu_read" {
  bucket = google_storage_bucket.capture.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.gpu.email}"
}

# Write datasets/ and models/ for #16 retrains and model promotion, and training/status.json (#28).
resource "google_storage_bucket_iam_member" "gpu_write" {
  bucket = google_storage_bucket.capture.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.gpu.email}"

  condition {
    title      = "datasets-models-training"
    expression = <<-EOT
      resource.name.startsWith("projects/_/buckets/${var.bucket_name}/objects/datasets/") ||
      resource.name.startsWith("projects/_/buckets/${var.bucket_name}/objects/models/") ||
      resource.name.startsWith("projects/_/buckets/${var.bucket_name}/objects/training/")
    EOT
  }
}

resource "google_artifact_registry_repository_iam_member" "gpu_pull" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.gpu.email}"
}

# The kiosk's URL (VITE_API_URL). Now on the recognition VM; the name stays so the address does too.
resource "google_compute_address" "gpu" {
  name         = "avc-gpu-ip"
  region       = local.gpu_region
  address_type = "EXTERNAL"

  depends_on = [google_project_service.services]
}

# Both VMs carry the avc-gpu tag: :8000 and SSH only from allowed_cidrs.
resource "google_compute_firewall" "gpu_allow" {
  name      = "avc-gpu-allow"
  network   = "default"
  direction = "INGRESS"
  priority  = 900

  allow {
    protocol = "tcp"
    ports    = ["22", "80", "8000"]
  }

  source_ranges = var.allowed_cidrs
  target_tags   = ["avc-gpu"]

  depends_on = [google_project_service.services]
}

# Explicit deny at priority 950 overrides the default VPC's default-allow-ssh (priority 65534),
# so connections to both :8000 and :22 from outside allowed_cidrs are refused.
resource "google_compute_firewall" "gpu_deny_other" {
  name      = "avc-gpu-deny-other"
  network   = "default"
  direction = "INGRESS"
  priority  = 950

  deny {
    protocol = "tcp"
    ports    = ["22", "80", "8000"]
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["avc-gpu"]

  depends_on = [google_project_service.services]
}

resource "google_compute_instance" "gpu" {
  name                      = "avc-gpu"
  machine_type              = var.gpu_machine_type
  zone                      = var.gpu_zone
  tags                      = ["avc-gpu"]
  allow_stopping_for_update = true
  desired_status            = "TERMINATED" # created stopped: a boot is a retrain, started by POST /retrain

  guest_accelerator {
    type  = "nvidia-l4"
    count = 1
  }

  # Live migration is unsupported with attached GPUs. Every boot is one retrain that powers off at the
  # end (train-startup.sh.tftpl); max_run_duration stops the VM if that never happens. With motion
  # blur (#32) seeds train longer: 90 min cut a 3-seed L4 run off in seed 2 (81 + 111 + ~110 epochs).
  scheduling {
    on_host_maintenance         = "TERMINATE"
    automatic_restart           = false
    instance_termination_action = "STOP"
    max_run_duration {
      seconds = 180 * 60
    }
  }

  boot_disk {
    initialize_params {
      image = data.google_compute_image.dlvm.self_link
      size  = 100
      type  = "pd-balanced"
    }
  }

  network_interface {
    network = "default"
    access_config {} # ephemeral: it pulls the image and reaches GCS, nothing connects to it
  }

  service_account {
    email  = google_service_account.gpu.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    startup-script = templatefile("${path.module}/train-startup.sh.tftpl", {
      region      = var.region
      gpu_image   = local.gpu_image
      bucket_name = var.bucket_name
    })
  }

  lifecycle {
    # Keep the resolved DLVM image on creation without recreating the VM when newer family images publish.
    # desired_status: an apply mid-retrain must not stop the VM.
    ignore_changes = [boot_disk[0].initialize_params[0].image, desired_status]
  }

  depends_on = [
    google_project_service.services,
    google_artifact_registry_repository_iam_member.gpu_pull,
  ]
}

# The capture API's POST /retrain starts the training VM (backend/app/training.py): get + start on
# this one instance, nothing else.
resource "google_project_iam_custom_role" "instance_starter" {
  role_id     = "avcInstanceStarter"
  title       = "AVC instance starter"
  permissions = ["compute.instances.get", "compute.instances.start"]
}

# POST /retrain waits on the start operation to report an L4 stockout at once; operations are
# project-level, so this can't sit on the instance binding below.
resource "google_project_iam_custom_role" "operation_reader" {
  role_id     = "avcOperationReader"
  title       = "AVC zone operation reader"
  permissions = ["compute.zoneOperations.get"]
}

resource "google_project_iam_member" "api_read_operations" {
  project = var.project_id
  role    = google_project_iam_custom_role.operation_reader.id
  member  = "serviceAccount:${google_service_account.api.email}"
}

resource "google_compute_instance_iam_member" "api_start_training" {
  project       = var.project_id
  zone          = google_compute_instance.gpu.zone
  instance_name = google_compute_instance.gpu.name
  role          = google_project_iam_custom_role.instance_starter.id
  member        = "serviceAccount:${google_service_account.api.email}"
}

resource "google_compute_instance" "recognize" {
  name                      = "avc-recognize"
  machine_type              = var.recognize_machine_type
  zone                      = var.recognize_zone
  tags                      = ["avc-gpu"]
  allow_stopping_for_update = true

  boot_disk {
    initialize_params {
      image = data.google_compute_image.debian.self_link
      size  = 50 # the image carries CUDA torch (~10 GB unpacked)
      type  = "pd-balanced"
    }
  }

  network_interface {
    network = "default"
    access_config {
      nat_ip = google_compute_address.gpu.address
    }
  }

  service_account {
    email  = google_service_account.recognize.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    startup-script = templatefile("${path.module}/recognize-startup.sh.tftpl", {
      region       = var.region
      gpu_image    = local.gpu_image
      bucket_name  = var.bucket_name
      cors_origins = join(",", var.cors_origins)
      idle_minutes = var.gpu_idle_minutes
    })
  }

  lifecycle {
    ignore_changes = [boot_disk[0].initialize_params[0].image]
  }

  depends_on = [
    google_project_service.services,
    google_artifact_registry_repository_iam_member.recognize_pull,
  ]
}

# Scoped to this instance only so the idle-stop cron can stop itself via the Compute API.
resource "google_compute_instance_iam_member" "recognize_self_stop" {
  project       = var.project_id
  zone          = google_compute_instance.recognize.zone
  instance_name = google_compute_instance.recognize.name
  role          = "roles/compute.instanceAdmin.v1"
  member        = "serviceAccount:${google_service_account.recognize.email}"
}

# Billing backstop (optional): emails the billing account admins at 50/90/100% of the monthly
# budget, so a forgotten GPU box surfaces in an inbox even if the idle stop ever breaks.
resource "google_billing_budget" "project" {
  count = var.billing_account_id != "" ? 1 : 0

  billing_account = var.billing_account_id
  display_name    = "auto-checkout monthly"

  budget_filter {
    projects = ["projects/${data.google_project.project.number}"]
  }

  amount {
    specified_amount {
      currency_code = var.budget_currency
      units         = tostring(var.monthly_budget_amount)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    threshold_percent = 1.0
  }
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }

  # No all_updates_rule: alerts go to the default IAM recipients (billing account admins) by email.

  depends_on = [google_project_service.services]
}