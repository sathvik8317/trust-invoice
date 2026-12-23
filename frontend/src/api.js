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

// One page of the current review document: original + persisted human
// corrections, rebuilt server-side per request. `version` is a token over the
// correction set, so the browser refetches exactly when a correction changed.
export function getPageImageUrl(jobId, pageIndex, version) {
  const base = `/api/jobs/${jobId}/pages/${pageIndex}.png`;
  return version ? `${base}?v=${encodeURIComponent(version)}` : base;
}

export function resolveField(jobId, body) {
  return axios.post(`/api/jobs/${jobId}/resolve`, body).then((res) => res.data);
}

export function finalizeJob(jobId) {
  return axios.post(`/api/jobs/${jobId}/finalize`).then((res) => res.data);
}

export function getFinalFileUrl(jobId) {
  return `/api/jobs/${jobId}/final`;
}

export function getInvoiceJsonUrl(jobId) {
  return `/api/jobs/${jobId}/invoice.json`;
}

export function getJobAudit(jobId) {
  return axios.get(`/api/jobs/${jobId}/audit`).then((res) => res.data);
}
