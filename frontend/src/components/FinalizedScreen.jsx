import { getInvoiceJsonUrl, getFinalFileUrl } from "../api.js";

// Final PDF link, structured invoice JSON link, "View Audit Trail".
export default function FinalizedScreen({ job, onViewAudit }) {
  return (
    <div className="screen finalized-screen">
      <div className="finalized-badge" aria-hidden="true">
        ✓
      </div>
      <h2>Invoice Finalized</h2>
      <p>
        This document passed TrustInvoice's trust check and was finalized
        {job.finalized_at ? ` on ${new Date(job.finalized_at).toLocaleString()}` : ""}.
      </p>

      <ul className="artifact-list">
        <li>
          <a className="artifact-card" href={getFinalFileUrl(job.id)} target="_blank" rel="noreferrer">
            <span className="artifact-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <path d="M14 2v6h6" />
                <path d="M9 15l2 2 4-4" />
              </svg>
            </span>
            <span>
              <p className="artifact-title">Final PDF</p>
              <p className="artifact-subtitle">The original document with your corrections applied</p>
            </span>
          </a>
        </li>
        <li>
          <a className="artifact-card" href={getInvoiceJsonUrl(job.id)} target="_blank" rel="noreferrer">
            <span className="artifact-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                <path d="M8 3H7a2 2 0 0 0-2 2v3a2 2 0 0 1-2 2 2 2 0 0 1 2 2v3a2 2 0 0 0 2 2h1" />
                <path d="M16 3h1a2 2 0 0 1 2 2v3a2 2 0 0 0 2 2 2 2 0 0 0-2 2v3a2 2 0 0 1-2 2h-1" />
              </svg>
            </span>
            <span>
              <p className="artifact-title">Structured Invoice JSON</p>
              <p className="artifact-subtitle">Resolved field values in machine-readable form</p>
            </span>
          </a>
        </li>
        <li>
          <button type="button" className="artifact-card" onClick={onViewAudit}>
            <span className="artifact-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="9" />
                <path d="M12 7v5l3 3" />
              </svg>
            </span>
            <span>
              <p className="artifact-title">Audit Trail</p>
              <p className="artifact-subtitle">What was extracted, flagged, and changed, and when</p>
            </span>
          </button>
        </li>
      </ul>
    </div>
  );
}
