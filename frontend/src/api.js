import axios from "axios";

export function getHealth() {
  return axios.get("/health").then((res) => res.data);
}

export function uploadInvoice(file, onProgress) {
  const formData = new FormData();
  formData.append("file", file);
  // No explicit Content-Type header here -- axios/XHR sets the multipart
  // boundary automatically for FormData bodies. Setting it manually breaks
  // the boundary and the backend can't parse the request.
  return axios.post("/api/upload", formData, { onUploadProgress: onProgress }).then((res) => res.data);
}

export function getJob(jobId) {
  return axios.get(`/api/jobs/${jobId}`).then((res) => res.data);
}

export function getJobFileUrl(jobId) {
  return `/api/jobs/${jobId}/file`;
}

// The current review document: original + persisted human corrections,
// rebuilt server-side per request (never mutates the original). `version`
// is a deterministic token over the current correction set -- pass it so
// the browser refetches exactly when a correction changed, and not
// otherwise. Empty/falsy version -> no query string (identical to the
// original, no corrections yet).
export function getJobPreviewUrl(jobId, version) {
  const base = `/api/jobs/${jobId}/preview.pdf`;
  return version ? `${base}?v=${encodeURIComponent(version)}` : base;
}

export function resolveField(jobId, body) {
  return axios.post(`/api/jobs/${jobId}/resolve`, body).then((res) => res.data);
}

export function finalizeJob(jobId) {
  return axios.post(`/api/jobs/${jobId}/finalize`).then((res) => res.data);
}

export function getSignedFileUrl(jobId) {
  return `/api/jobs/${jobId}/signed`;
}

export function getInvoiceJsonUrl(jobId) {
  return `/api/jobs/${jobId}/invoice.json`;
}

export function getJobAudit(jobId) {
  return axios.get(`/api/jobs/${jobId}/audit`).then((res) => res.data);
}
