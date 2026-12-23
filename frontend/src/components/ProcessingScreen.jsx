import { useEffect, useState } from "react";
import { getJob } from "../api.js";

// Each step is only marked done/active once the backend has actually
// reported that status -- never a timer or a guess. "decided" is included
// as a step so the checklist reads as complete right before the screen
// switches to the Trust Check Summary; it's never rendered for long since
// reaching it triggers onDecided() immediately.
const STEPS = [
  { key: "uploaded", label: "Reading document..." },
  { key: "extracting", label: "Extracting invoice fields..." },
  { key: "validating", label: "Checking invoice data..." },
  { key: "decided", label: "Preparing trust assessment..." },
];
const STEP_ORDER = STEPS.map((s) => s.key);
const TERMINAL_STATUSES = new Set(["decided", "finalized"]);

// Polls GET /api/jobs/{id} until extraction+validation+decision reach a
// terminal status, then hands off to App.jsx via onDecided/onError. Field
// review UI is built in Phase 9+.
export default function ProcessingScreen({ jobId, onDecided, onError }) {
  const [status, setStatus] = useState(null);

  useEffect(() => {
    let cancelled = false;
    let timer;

    async function poll() {
      try {
        const data = await getJob(jobId);
        if (cancelled) return;

        if (data.status === "error") {
          onError(data.error_message || "Something went wrong while processing this document.");
          return;
        }
        if (TERMINAL_STATUSES.has(data.status)) {
          onDecided(data);
          return;
        }

        setStatus(data.status);
        timer = setTimeout(poll, 1000);
      } catch (err) {
        if (!cancelled) onError(err.response?.data?.detail || "Could not check job status.");
      }
    }

    poll();

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  const currentIndex = status ? STEP_ORDER.indexOf(status) : -1;
  // Reflects real, already-reached backend stages only -- never a timer or
  // a guess (Phase 12 Sec 7). currentIndex + 1 stages "done or active" out
  // of STEPS.length.
  const progressPercent = currentIndex >= 0 ? ((currentIndex + 1) / STEPS.length) * 100 : 0;

  return (
    <div className="screen processing-screen">
      <div className="processing-progress" role="progressbar" aria-valuenow={Math.round(progressPercent)} aria-valuemin={0} aria-valuemax={100}>
        <div className="processing-progress-fill" style={{ width: `${progressPercent}%` }} />
      </div>
      <ul className="processing-steps">
        {STEPS.map((step, index) => {
          const isDone = currentIndex > index;
          const isActive = currentIndex === index;
          return (
            <li
              key={step.key}
              className={`processing-step${isDone ? " done" : ""}${isActive ? " active" : ""}`}
              data-testid={`step-${step.key}`}
            >
              <span className="step-icon">{isDone ? "✓" : isActive ? "…" : ""}</span>
              {step.label}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
