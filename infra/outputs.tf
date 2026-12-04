output "api_url" {
  description = "Capture API base URL — set frontend VITE_CAPTURE_API_URL to this."
  value       = google_cloud_run_v2_service.api.uri
}

output "bucket_name" {
  description = "Capture bucket (retained on teardown)."
  value       = google_storage_bucket.capture.name
}

output "gpu_url" {
  description = "GPU recognition API base URL — set frontend VITE_API_URL to this."
  value       = "http://${google_compute_address.gpu.address}:8000"
}

output "gpu_ip" {
  description = "Regional static external IP of the GPU box."
  value       = google_compute_address.gpu.address
}

output "gpu_instance_id" {
  description = "Compute Engine instance name of the GPU box."
  value       = google_compute_instance.gpu.name
}

output "gpu_zone" {
  description = "Compute Engine zone of the GPU box."
  value       = google_compute_instance.gpu.zone
}