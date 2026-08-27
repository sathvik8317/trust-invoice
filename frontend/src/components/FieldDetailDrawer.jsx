import { useState } from "react";
import PdfViewer from "./PdfViewer.jsx";
import { getJobPreviewUrl, resolveField } from "../api.js";

const DECISION_LABELS = {
  auto_approved: "Auto-approved",
  review: "Human review required",
  blocked: "Blocked",
};

const LINE_ITEM_NAME = /^line_items\[(\d+)\]\.(.+)$/;

function titleCase(snakeCase) {
  return snakeCase.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatFieldName(name) {
  const match = name.match(LINE_ITEM_NAME);
  if (match) {
    const [, index, subfield] = match;
    return `Line Item ${Number(index) + 1} - ${titleCase(subfield)}`;
  }
  return titleCase(name);
}

function formatConfidence(confidence) {
  if (confidence === null || confidence === undefined) return null;
  return `Extraction confidence: ${(confidence * 100).toFixed(1)}%`;
}

// field.value is the raw extraction, preserved forever (CLAUDE.md Decision
// 7) -- but showing it after a successful Correct would look contradictory
// next to an Auto-approved badge. Show the correction once one exists; the
// raw value stays intact in the backend/audit trail regardless.
function displayValue(field) {
  if (field.resolution_action === "correct" && field.resolved_value != null) {
    return field.resolved_value;
  }
  return field.value;
}

// Backend joins multiple applicable reasons with " | ", in priority order
// (hard failure, soft failure, low confidence, missing) -- CLAUDE.md Sec 9.
// Split for display only; never generate new reasoning text here.
function reasonList(reason) {
  if (!reason) return [];
  return reason.split(" | ");
}

// Every field a failed rule touches shares equal blame -- CLAUDE.md's
// cross-field attribution decision. This only reports what the backend has
// already established (job.validations), never guesses a "likely" culprit.
function relatedFields(job, field) {
  const rules = job.validations.filter((v) => v.result === "failed" && v.fields_touched.includes(field.name));
  const others = new Set();
  for (const rule of rules) {
    for (const name of rule.fields_touched) {
      if (name !== field.name) others.add(name);
    }
  }
  return [...others];
}

// Deterministic version token for the resolved preview PDF: exactly the
// fields a reviewer has actually changed the visible value of (the same
// "resolved_value present and != raw value" set the backend redacts), in
// job order. Changes iff the correction set changes -- so the Viewer
// refetches after a correction and never otherwise. No random component.
function previewVersion(fields) {
  return fields
    .filter((f) => f.resolution_action === "correct" && f.resolved_value != null && f.resolved_value !== f.value)
    .map((f) => `${f.name}=${f.resolved_value}`)
    .join("|");
}

// Resolves the field's source bbox and its DWS page dimensions (job.pages
// is indexed by page_index, per CLAUDE.md's Response structure note) --
// PdfViewer converts these into a highlight inside the real Viewer itself
// (item 5: no more separate CSS-box preview alongside it).
function sourceRegion(job, field) {
  const bbox = field.bbox || field.source_bboxes?.[0]?.bbox;
  const page = field.page_index != null ? job.pages[field.page_index] : null;
  return { bbox, page };
}

// A drawer-level marker character for each severity -- text/icon, never
// color alone, matching the field-row badges (CLAUDE.md/Phase 12 Sec 4/16).
const SEVERITY_ICON = { blocked: "✕", review: "⚠" };

// Right-side drawer over a dimmed Trust Check Summary (App Flow Sec 8) --
// never a new page. Confirm/Correct only render for fields requiring
// resolution; auto-approved fields are viewable but not actionable.
export default function FieldDetailDrawer({ job, field, onClose, onResolved, onToast }) {
  const [correcting, setCorrecting] = useState(false);
  const [correctionValue, setCorrectionValue] = useState(displayValue(field) ?? "");
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState(null);

  const isFlagged = field.decision === "review" || field.decision === "blocked";
  const others = isFlagged ? relatedFields(job, field) : [];
  const region = sourceRegion(job, field);

  async function handleConfirm() {
    setBusy(true);
    setLocalError(null);
    try {
      const updatedJob = await resolveField(job.id, { field_name: field.name, action: "confirm" });
      onResolved(updatedJob);
      onToast("Field confirmed.");
      onClose();
    } catch (err) {
      setLocalError(err.response?.data?.detail || "Could not confirm this field. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveCorrection() {
    if (!correctionValue.trim()) {
      setLocalError("Enter a value.");
      return;
    }
    setBusy(true);
    setLocalError(null);
    try {
      const updatedJob = await resolveField(job.id, {
        field_name: field.name,
        action: "correct",
        value: correctionValue,
      });
      onResolved(updatedJob);
      const updatedField = updatedJob.fields.find((f) => f.name === field.name);
      // The backend, not this 200 response, decides whether the correction
      // actually resolved anything.
      if (updatedField?.decision === "auto_approved") {
        onToast("Correction saved and resolved.");
        onClose();
      } else {
        setCorrecting(false); // stay open, showing the still-flagged state below
      }
    } catch (err) {
      setLocalError(err.response?.data?.detail || "Could not save this correction. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="field-detail-drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawer-header">
          <button type="button" className="drawer-close" onClick={onClose} aria-label="Close">
            ×
          </button>
          <h3>{formatFieldName(field.name)}</h3>
        </div>

        {/* Scrollable content -- the action footer below stays fixed so
            Confirm/Correct are never pushed off-screen by a tall Viewer
            (App Flow Sec 8: the drawer must fit the viewport, not the
            other way around). */}
        <div className="drawer-body">
          <p className="drawer-value">{displayValue(field) ?? "-"}</p>

          <span className={`decision-badge decision-${field.decision || "unknown"}`}>
            {DECISION_LABELS[field.decision] || "Not yet decided"}
          </span>

          {reasonList(field.reason).length > 0 && (
            <div className={`drawer-reasons drawer-reasons--${field.decision}`}>
              {reasonList(field.reason).map((reason) => (
                <p key={reason} className="drawer-reason">
                  <span aria-hidden="true">{SEVERITY_ICON[field.decision] || "⚠"}</span> {reason}
                </p>
              ))}
            </div>
          )}

          {others.length > 0 && (
            <p className="cross-field-note">
              <span className="cross-field-icon" aria-hidden="true">
                ⚠
              </span>
              <span>
                This check also involves {others.length} other field{others.length > 1 ? "s" : ""}:{" "}
                {others.map(formatFieldName).join(", ")}. It isn't possible to say which value is wrong without
                review.
              </span>
            </p>
          )}

          {formatConfidence(field.confidence) && (
            <p className="field-confidence">{formatConfidence(field.confidence)}</p>
          )}

          <PdfViewer
            documentUrl={getJobPreviewUrl(job.id, previewVersion(job.fields))}
            pageIndex={field.page_index}
            bbox={region.bbox}
            dwsPageWidth={region.page?.width}
            dwsPageHeight={region.page?.height}
          />
        </div>

        <div className="drawer-footer">
          {localError && <p className="error-message">{localError}</p>}

          {!correcting ? (
            <>
              {isFlagged && (
                <button type="button" className="btn-confirm" onClick={handleConfirm} disabled={busy}>
                  Confirm
                </button>
              )}
              <button type="button" className="btn-correct" onClick={() => setCorrecting(true)} disabled={busy}>
                {isFlagged ? "Correct" : "Edit"}
              </button>
            </>
          ) : (
            <div className="correction-input">
              <input
                type="text"
                value={correctionValue}
                onChange={(event) => setCorrectionValue(event.target.value)}
                disabled={busy}
                autoFocus
              />
              <button type="button" className="btn-correct" onClick={handleSaveCorrection} disabled={busy}>
                Save
              </button>
              <button type="button" onClick={() => setCorrecting(false)} disabled={busy}>
                Cancel
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
