import { useRef, useState } from "react";
import { uploadInvoice } from "../api.js";

// Must match backend config.MAX_UPLOAD_SIZE_BYTES (backend/app/config.py) --
// no shared config between frontend/backend in this architecture, so this
// is a documented duplicate, not a source of truth.
const MAX_SIZE_BYTES = 20 * 1024 * 1024;

function validate(file) {
  if (!file) return "No file selected.";
  const isPdfType = file.type === "application/pdf";
  const isPdfName = file.name.toLowerCase().endsWith(".pdf");
  if (!isPdfType && !isPdfName) return "Only PDF files are accepted.";
  if (file.size === 0) return "File is empty.";
  if (file.size > MAX_SIZE_BYTES) return `File exceeds the ${MAX_SIZE_BYTES / (1024 * 1024)}MB upload limit.`;
  return null;
}

// Entry point: drag/drop + file picker, client-side type/size reject before
// any processing (App Flow Sec 7). onUploaded(jobId, file) -- the file is
// kept by App.jsx so a pipeline-stage error can retry without forcing a
// re-upload (App Flow Journey 3).
export default function UploadScreen({ onUploaded }) {
  const [error, setError] = useState(null);
  const [progress, setProgress] = useState(null);
  const [dragActive, setDragActive] = useState(false);
  const inputRef = useRef(null);

  async function handleFile(file) {
    const validationError = validate(file);
    if (validationError) {
      setError(validationError);
      return;
    }

    setError(null);
    setProgress(0);
    try {
      const { job_id: jobId } = await uploadInvoice(file, (event) => {
        if (event.total) setProgress(Math.round((event.loaded / event.total) * 100));
      });
      onUploaded(jobId, file);
    } catch (err) {
      setError(err.response?.data?.detail || "Upload failed. Please try again.");
      setProgress(null);
    }
  }

  function handleDrop(event) {
    event.preventDefault();
    setDragActive(false);
    handleFile(event.dataTransfer.files?.[0]);
  }

  return (
    <div className="screen upload-screen">
      <div
        className={`dropzone${dragActive ? " dropzone-active" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
        role="button"
        tabIndex={0}
      >
        <svg
          className="dropzone-icon"
          width="36"
          height="36"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.75"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M12 15V3" />
          <path d="M7 8l5-5 5 5" />
          <path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />
        </svg>
        <p className="dropzone-text">Upload a PDF invoice to verify it</p>
        <p className="dropzone-hint">Drag and drop, or click to choose a file</p>
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf"
          onChange={(event) => handleFile(event.target.files?.[0])}
          style={{ display: "none" }}
        />
      </div>
      <p className="upload-support-text">PDF files up to 20MB</p>
      {progress !== null && <p data-testid="upload-progress">Uploading: {progress}%</p>}
      {error && (
        <p className="error-message" data-testid="upload-error">
          {error}
        </p>
      )}
    </div>
  );
}
