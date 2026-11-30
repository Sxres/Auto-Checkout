output "api_url" {
  description = "Capture API base URL — set frontend VITE_CAPTURE_API_URL to this."
  value       = google_cloud_run_v2_service.api.uri
}

output "bucket_name" {
  description = "Capture bucket (retained on teardown)."
  value       = google_storage_bucket.capture.name
}