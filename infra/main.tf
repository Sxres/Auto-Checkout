# Auto Vision Checkout capture stack (issue #14, migrated from AWS SAM to GCP): one GCS
# bucket, the capture API (FastAPI on Cloud Run), and the #12 annotator (Cloud Run triggered
# by Eventarc on raw/ uploads). Recognition (#21) and retrain (#16) add to this stack later.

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
  for_each = toset([
    "run.googleapis.com",
    "eventarc.googleapis.com",
    "storage.googleapis.com",
    "artifactregistry.googleapis.com",
    "pubsub.googleapis.com",
    "iamcredentials.googleapis.com",
    "compute.googleapis.com",
  ])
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

resource "google_service_account" "eventarc" {
  account_id   = "avc-eventarc"
  display_name = "Auto Checkout Eventarc trigger"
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
    title = "raw-and-captures"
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

resource "google_project_iam_member" "eventarc_receiver" {
  project = var.project_id
  role    = "roles/eventarc.eventReceiver"
  member  = "serviceAccount:${google_service_account.eventarc.email}"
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
      max_instance_count = 10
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

      resources {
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
    timeout         = "900s"
    # One annotation at a time: Cloud Run's filesystem is in-memory and counts against RAM,
    # and two concurrent torch runs would risk OOM.
    max_instance_request_concurrency = 1

    scaling {
      max_instance_count = 5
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
  member   = "serviceAccount:${google_service_account.eventarc.email}"
}

# Eventarc can only filter GCS events by bucket, not object prefix, so a bucket notification
# publishes just raw/ uploads to a topic and Eventarc routes that topic to the annotator. The
# annotator writes captures/, which never matches the raw/ prefix, so it cannot trigger itself.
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

# No retry_policy: retries are on by default (setting max_attempts would disable them).
resource "google_eventarc_trigger" "raw_uploads" {
  name     = "avc-raw-uploads"
  location = var.region

  matching_criteria {
    attribute = "type"
    value     = "google.cloud.pubsub.topic.v1.messagePublished"
  }

  transport {
    pubsub {
      topic = google_pubsub_topic.raw_uploads.id
    }
  }

  destination {
    cloud_run_service {
      service = google_cloud_run_v2_service.annotator.name
      region  = var.region
      path    = "/"
    }
  }

  service_account = google_service_account.eventarc.email

  depends_on = [
    google_project_iam_member.eventarc_receiver,
    google_cloud_run_v2_service_iam_member.annotator_invoker,
    google_storage_notification.raw_uploads,
  ]
}