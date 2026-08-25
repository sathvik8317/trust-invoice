import { useEffect, useState } from "react";
import { getJobAudit } from "../api.js";

// Full log for this invoice: extraction, validation, decision, every human
// action, timestamps (App Flow Sec 2/7). Fetched directly from
// GET /api/jobs/{id}/audit -- never hard-coded, never locally recomputed
// (CLAUDE.md Sec 6). The backend already orders chronologically; sorted
// again here defensively so the trail stays correct even if that ever
// changes, per Phase 11's "do not depend on frontend insertion order."

const ACTION_LABELS = {
  extracted: "Extraction",
  validated: "Validation",
  decided: "Decision",
  confirm: "Confirm",
  correct: "Correction",
  finalize_requested: "Finalize Requested",
  finalized: "Finalized",
  finalize_failed: "Finalize Failed",
};

const ACTOR_LABELS = {
  system: "System",
  reviewer: "Reviewer",
};

const LINE_ITEM_NAME = /^line_items\[(\d+)\]\.(.+)$/;

function titleCase(snakeCase) {
  return snakeCase.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatFieldName(name) {
  if (!name) return null;
  const match = name.match(LINE_ITEM_NAME);
  if (match) {
    const [, index, subfield] = match;
    return `Line Item ${Number(index) + 1} - ${titleCase(subfield)}`;
  }
  return titleCase(name);
}

function formatTimestamp(timestamp) {
  return new Date(timestamp).toLocaleString();
}

export default function AuditTrail({ jobId, onBack }) {
  const [events, setEvents] = useState(null);
  const [error, setError] = useState(null);
  const [retryToken, setRetryToken] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setEvents(null);
    setError(null);

    getJobAudit(jobId)
      .then((data) => {
        if (!cancelled) setEvents(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err.response?.data?.detail || "Could not load the audit trail.");
      });

    return () => {
      cancelled = true;
    };
  }, [jobId, retryToken]);

  const sortedEvents = events
    ? [...events].sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp))
    : null;

  return (
    <div className="screen audit-trail">
      <h2>Audit Trail</h2>
      <p className="audit-explainer">
        The complete history for this invoice: what was extracted, what was flagged and why, what a
        reviewer changed, and when.
      </p>

      {error && (
        <div className="audit-error">
          <p>{error}</p>
          <button type="button" onClick={() => setRetryToken((n) => n + 1)}>
            Retry
          </button>
        </div>
      )}

      {!sortedEvents && !error && <p>Loading audit trail…</p>}

      {sortedEvents && sortedEvents.length === 0 && <p>No audit events recorded yet.</p>}

      {sortedEvents && sortedEvents.length > 0 && (
        <ul className="audit-list">
          {sortedEvents.map((event) => (
            <li key={event.id} className={`audit-event audit-event--${event.actor}`}>
              <div className="audit-event-header">
                <span className="audit-action">{ACTION_LABELS[event.action] || event.action}</span>
                <span className={`audit-actor audit-actor-${event.actor}`}>
                  {ACTOR_LABELS[event.actor] || event.actor}
                </span>
                <span className="audit-timestamp">{formatTimestamp(event.timestamp)}</span>
              </div>

              {event.field_name && <div className="audit-field-name">{formatFieldName(event.field_name)}</div>}

              {event.action === "correct" && (
                <div className="audit-change">
                  <span className="audit-before">{event.before_value ?? "-"}</span>
                  <span className="audit-arrow"> → </span>
                  <span className="audit-after">{event.after_value ?? "-"}</span>
                </div>
              )}

              {event.detail && <div className="audit-detail">{event.detail}</div>}
            </li>
          ))}
        </ul>
      )}

      <button type="button" onClick={onBack}>
        Back
      </button>
    </div>
  );
}
