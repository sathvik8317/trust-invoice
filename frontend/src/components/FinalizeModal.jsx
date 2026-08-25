import { useState } from "react";
import { finalizeJob } from "../api.js";

// The one confirmation gate before signing -- Cancel sends nothing to DWS.
// Signing is the only irreversible-style action in this flow (CLAUDE.md
// Sec 15 Decision 1/2), so it keeps this step even though Confirm/Correct
// elsewhere don't need one.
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
      setError(err.response?.data?.detail || "Signing failed. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={busy ? undefined : onCancel}>
      <div className="modal finalize-modal" onClick={(event) => event.stopPropagation()}>
        <h3>Finalize &amp; Sign</h3>
        <p>You are about to digitally sign this document. This action cannot be undone.</p>

        {error && <p className="error-message">{error}</p>}

        <div className="modal-actions">
          <button type="button" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button type="button" onClick={handleConfirm} disabled={busy}>
            {busy ? "Signing…" : "Confirm & Sign"}
          </button>
        </div>
      </div>
    </div>
  );
}
