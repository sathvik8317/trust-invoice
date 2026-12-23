import { useEffect, useState } from "react";
import FieldDetailDrawer from "./FieldDetailDrawer.jsx";
import FinalizeModal from "./FinalizeModal.jsx";

// Renders exactly what GET /api/jobs/{id} returns -- never recomputes a
// decision, never infers Blocked/Review from confidence (CLAUDE.md Sec 6/7).

const DECISION_LABELS = {
  auto_approved: "Auto-approved",
  review: "Human review required",
  blocked: "Blocked",
};

const DECISION_ICONS = {
  auto_approved: "✓",
  review: "⚠",
  blocked: "✕",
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
  // Never framed as a probability ("X% likely correct") -- CLAUDE.md Sec 5:
  // confidence is a heuristic signal, not a probability.
  if (confidence === null || confidence === undefined) return null;
  return confidence === 1 ? "Found word for word in the document" : "Not found word for word in the document";
}

// field.value is the raw extraction, preserved forever (CLAUDE.md Decision
// 7) -- but showing it as the primary display value after a successful
// Correct would look contradictory next to an Auto-approved badge (the
// visibly-wrong raw value, marked approved). Show the correction once one
// exists; the raw value stays intact in the backend/audit trail regardless.
function displayValue(field) {
  if (field.resolution_action === "correct" && field.resolved_value != null) {
    return field.resolved_value;
  }
  return field.value;
}

function groupLineItems(fields) {
  const groups = {};
  for (const f of fields) {
    const match = f.name.match(LINE_ITEM_NAME);
    if (match) {
      const index = Number(match[1]);
      (groups[index] ??= []).push(f);
    }
  }
  return groups;
}

function isFlagged(field) {
  return field.decision === "blocked" || field.decision === "review";
}

// Blocked before Review -- a purely presentational sort for this screen's
// list order. Never touches job.fields itself or any backend ordering/data
// semantics (Phase 12 Sec 3).
const SEVERITY_RANK = { blocked: 0, review: 1 };
function bySeverity(a, b) {
  return SEVERITY_RANK[a.decision] - SEVERITY_RANK[b.decision];
}

function DecisionBadge({ decision }) {
  if (!decision) return null;
  return (
    <span className={`decision-badge decision-${decision}`}>
      {DECISION_ICONS[decision]} {DECISION_LABELS[decision]}
    </span>
  );
}

function FieldRow({ field, onSelect }) {
  const confidenceText = formatConfidence(field.confidence);
  return (
    <li className={`field-row decision-${field.decision || "unknown"}`}>
      <button type="button" className="field-row-button" onClick={() => onSelect(field.name)}>
        <div className="field-row-main">
          <span className="field-name">{formatFieldName(field.name)}</span>
          <span className="field-value">{displayValue(field) ?? "-"}</span>
          <DecisionBadge decision={field.decision} />
        </div>
        {confidenceText && <div className="field-confidence">{confidenceText}</div>}
        {field.reason && <div className="field-reason">{field.reason}</div>}
      </button>
    </li>
  );
}

// Clicking a flagged reason opens the drawer for the first field carrying
// that exact reason text. Multiple fields can share one reason (every
// field a failed rule touches gets the same text) -- the drawer itself
// then shows the full cross-field picture, so picking the first match
// loses nothing.
function fieldNameForReason(fields, reason) {
  const match = fields.find((f) => f.reason && f.reason.includes(reason));
  return match?.name ?? null;
}

export default function TrustCheckSummary({ job, onJobUpdated, onFinalized }) {
  const [selectedFieldName, setSelectedFieldName] = useState(null);
  const [toast, setToast] = useState(null);
  const [showFinalizeModal, setShowFinalizeModal] = useState(false);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(null), 3000);
    return () => clearTimeout(timer);
  }, [toast]);

  const trustCheck = job.trust_check;
  const fields = job.fields;
  const topLevelFields = fields.filter((f) => !f.name.startsWith("line_items["));
  const lineItemGroups = groupLineItems(fields);
  const lineItemIndices = Object.keys(lineItemGroups)
    .map(Number)
    .sort((a, b) => a - b);

  const selectedField = selectedFieldName ? fields.find((f) => f.name === selectedFieldName) : null;

  // Blocked + Review fields surface first, flat and sorted by severity, so
  // a reviewer sees exactly what needs action before anything else --
  // never a scroll past a wall of Auto-approved rows first (Phase 12 Sec
  // 3). Auto-approved fields stay available below, just visually quieter,
  // grouped the same way as before for document-shape context.
  const needsAttention = [...fields].filter(isFlagged).sort(bySeverity);
  const approvedTopLevel = topLevelFields.filter((f) => !isFlagged(f));
  const approvedLineItemIndices = lineItemIndices.filter((index) =>
    lineItemGroups[index].some((f) => !isFlagged(f))
  );

  // Renders what the backend already decided per field -- not a locally
  // recomputed decision, just a read of existing decision/resolved flags
  // to drive button enablement. The backend re-checks this independently
  // on POST /finalize regardless of what this button shows (CLAUDE.md's
  // "backend must also enforce the same rule" requirement).
  const unresolvedCount = fields.filter(
    (f) => (f.decision === "review" || f.decision === "blocked") && !f.resolved
  ).length;
  const canFinalize = job.status === "decided" && unresolvedCount === 0;

  return (
    <div className="screen trust-check-summary">
      <h2>Trust Check</h2>
      <p className="trust-check-explainer">
        Two independent checks: <strong>confidence</strong> (whether each value is printed in the document) and{" "}
        <strong>validation</strong> (whether the value makes sense). Neither is combined into a single score.
      </p>

      <p className="coverage" data-testid="coverage">
        {trustCheck.extracted_fields} fields extracted out of {trustCheck.total_fields} ({trustCheck.extracted_fields}/
        {trustCheck.total_fields})
      </p>

      <ul className="decision-counts">
        <li className="count-auto-approved" data-testid="count-auto-approved">
          ✓ {trustCheck.auto_approved} Auto-approved
        </li>
        <li className="count-review" data-testid="count-review">
          ⚠ {trustCheck.review} Human review required
        </li>
        <li className="count-blocked" data-testid="count-blocked">
          ✕ {trustCheck.blocked} Blocked
        </li>
      </ul>

      {trustCheck.flagged_reasons.length > 0 && (
        <div className="why-section" data-testid="why-section">
          <h3>Why?</h3>
          <ul>
            {trustCheck.flagged_reasons.map((reason) => (
              <li key={reason}>
                <button
                  type="button"
                  className="flagged-reason"
                  onClick={() => setSelectedFieldName(fieldNameForReason(fields, reason))}
                >
                  {reason}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {needsAttention.length > 0 && (
        <section className="needs-attention">
          <h3>Needs Attention</h3>
          <ul>
            {needsAttention.map((f) => (
              <FieldRow key={f.id} field={f} onSelect={setSelectedFieldName} />
            ))}
          </ul>
        </section>
      )}

      <section className="field-list field-list--quiet">
        <h3>Auto-approved</h3>
        <ul>
          {approvedTopLevel.map((f) => (
            <FieldRow key={f.id} field={f} onSelect={setSelectedFieldName} />
          ))}
        </ul>

        {approvedLineItemIndices.length > 0 && (
          <>
            <h3>Line Items</h3>
            {approvedLineItemIndices.map((index) => (
              <div key={index} className="line-item-group">
                <h4>Line Item {index + 1}</h4>
                <ul>
                  {lineItemGroups[index]
                    .filter((f) => !isFlagged(f))
                    .map((f) => (
                      <FieldRow key={f.id} field={f} onSelect={setSelectedFieldName} />
                    ))}
                </ul>
              </div>
            ))}
          </>
        )}
      </section>

      <div className="finalize-bar">
        <button
          type="button"
          className="finalize-button"
          disabled={!canFinalize}
          onClick={() => setShowFinalizeModal(true)}
        >
          Finalize
        </button>
        {unresolvedCount > 0 && (
          <span className="finalize-hint">
            Resolve {unresolvedCount} more flagged field{unresolvedCount > 1 ? "s" : ""} to enable.
          </span>
        )}
      </div>

      {selectedField && (
        <FieldDetailDrawer
          job={job}
          field={selectedField}
          onClose={() => setSelectedFieldName(null)}
          onResolved={onJobUpdated}
          onToast={setToast}
        />
      )}

      {showFinalizeModal && (
        <FinalizeModal
          jobId={job.id}
          onCancel={() => setShowFinalizeModal(false)}
          onFinalized={(updatedJob) => {
            setShowFinalizeModal(false);
            onFinalized(updatedJob);
          }}
        />
      )}

      {toast && (
        <div className="toast" data-testid="toast">
          {toast}
        </div>
      )}
    </div>
  );
}
