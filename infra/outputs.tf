output "api_url" {
  description = "Capture API base URL — set frontend VITE_CAPTURE_API_URL to this."
  value       = google_cloud_run_v2_service.api.uri
}

output "bucket_name" {
  description = "Capture bucket (retained on teardown)."
  value       = google_storage_bucket.capture.name
}

output "recognize_url" {
  description = "Recognition API base URL — set frontend VITE_API_URL to this."
  value       = "http://${google_compute_address.gpu.address}:8000"
}

output "recognize_ip" {
  description = "Regional static external IP of the recognition VM."
  value       = google_compute_address.gpu.address
}

output "recognize_instance" {
  description = "Compute Engine instance name of the recognition VM."
  value       = google_compute_instance.recognize.name
}

output "recognize_zone" {
  description = "Compute Engine zone of the recognition VM."
  value       = google_compute_instance.recognize.zone
}

output "train_instance" {
  description = "Compute Engine instance name of the L4 training VM (started by POST /retrain)."
  value       = google_compute_instance.gpu.name
}

output "train_zone" {
  description = "Compute Engine zone of the L4 training VM."
  value       = google_compute_instance.gpu.zone
}
