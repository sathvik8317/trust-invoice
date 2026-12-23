import { useState } from "react";
import { finalizeJob } from "../api.js";

// The one confirmation gate before signing -- Cancel changes nothing.
// Finalizing is the only irreversible step in this flow, so it keeps this
// confirmation even though Confirm/Correct elsewhere don't need one.
export default function FinalizeModal({ jobId, onCancel, onFinalized }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function handleConfirm() {
    setBusy(true);
    setError(null);
    try {
      const updatedJob = await finalizeJob(jobId);
      onFinalized(updatedJob);
    } catch (err) {
      setError(err.response?.data?.detail || "Finalizing failed. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={busy ? undefined : onCancel}>
      <div className="modal finalize-modal" onClick={(event) => event.stopPropagation()}>
        <h3>Finalize</h3>
        <p>You are about to finalize this document. This action cannot be undone.</p>

        {error && <p className="error-message">{error}</p>}

        <div className="modal-actions">
          <button type="button" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button type="button" onClick={handleConfirm} disabled={busy}>
            {busy ? "Finalizing…" : "Confirm"}
          </button>
        </div>
      </div>
    </div>
  );
}
