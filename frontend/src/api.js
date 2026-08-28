import axios from "axios";

// Backend origin. Empty in local development -- Vite's dev server proxies
// /api and /health to http://127.0.0.1:8000 (see vite.config.js), so
// relative paths just work. For a hosted frontend, set VITE_API_BASE_URL
// to the deployed backend origin (e.g. https://trust-invoice-api.onrender.com);
// every request and every file/URL builder below is then absolute against it.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

const http = axios.create({ baseURL: API_BASE });

// Absolute URL for endpoints consumed as a bare URL string (PDF <a href>,
// Nutrient Viewer `document:`), not via the axios client. Identical to the
// old relative path when API_BASE is empty.
function apiUrl(path) {
  return `${API_BASE}${path}`;
}

export function getHealth() {
  return http.get("/health").then((res) => res.data);
}

export function uploadInvoice(file, onProgress) {
  const formData = new FormData();
  formData.append("file", file);
  // No explicit Content-Type header here -- axios/XHR sets the multipart
  // boundary automatically for FormData bodies. Setting it manually breaks
  // the boundary and the backend can't parse the request.
  return http.post("/api/upload", formData, { onUploadProgress: onProgress }).then((res) => res.data);
}

export function getJob(jobId) {
  return http.get(`/api/jobs/${jobId}`).then((res) => res.data);
}

export function getJobFileUrl(jobId) {
  return apiUrl(`/api/jobs/${jobId}/file`);
}

// The current review document: original + persisted human corrections,
// rebuilt server-side per request (never mutates the original). `version`
// is a deterministic token over the current correction set -- pass it so
// the browser refetches exactly when a correction changed, and not
// otherwise. Empty/falsy version -> no query string (identical to the
// original, no corrections yet).
export function getJobPreviewUrl(jobId, version) {
  const base = apiUrl(`/api/jobs/${jobId}/preview.pdf`);
  return version ? `${base}?v=${encodeURIComponent(version)}` : base;
}

export function resolveField(jobId, body) {
  return http.post(`/api/jobs/${jobId}/resolve`, body).then((res) => res.data);
}

export function finalizeJob(jobId) {
  return http.post(`/api/jobs/${jobId}/finalize`).then((res) => res.data);
}

export function getSignedFileUrl(jobId) {
  return apiUrl(`/api/jobs/${jobId}/signed`);
}

export function getInvoiceJsonUrl(jobId) {
  return apiUrl(`/api/jobs/${jobId}/invoice.json`);
}

export function getJobAudit(jobId) {
  return http.get(`/api/jobs/${jobId}/audit`).then((res) => res.data);
}
