import { useCallback, useState } from "react";
import UploadScreen from "./components/UploadScreen.jsx";
import ProcessingScreen from "./components/ProcessingScreen.jsx";
import TrustCheckSummary from "./components/TrustCheckSummary.jsx";
import FinalizedScreen from "./components/FinalizedScreen.jsx";
import AuditTrail from "./components/AuditTrail.jsx";
import ErrorState from "./components/ErrorState.jsx";
import { uploadInvoice } from "./api.js";
import "./styles.css";

// Screen-state machine -- see CLAUDE.md Sec 6 (frontend renders what
// GET /api/jobs/{id} returns, never recomputes a decision locally). Header
// nav ("New Upload" etc, App Flow Sec 3) and the remaining screens land in
// Phase 9+.
export default function App() {
  const [screen, setScreen] = useState("upload");
  const [jobId, setJobId] = useState(null);
  const [job, setJob] = useState(null);
  const [file, setFile] = useState(null); // kept so a pipeline-stage error can retry without re-upload
  const [errorMessage, setErrorMessage] = useState(null);

  function handleUploaded(newJobId, uploadedFile) {
    setJobId(newJobId);
    setFile(uploadedFile);
    setScreen("processing");
  }

  const handleDecided = useCallback((jobData) => {
    setJob(jobData);
    setScreen("summary");
  }, []);

  const handleFinalized = useCallback((jobData) => {
    setJob(jobData);
    setScreen("finalized");
  }, []);

  const handleError = useCallback((message) => {
    setErrorMessage(message);
    setScreen("error");
  }, []);

  async function handleRetry() {
    if (!file) {
      setScreen("upload");
      return;
    }
    try {
      const { job_id: newJobId } = await uploadInvoice(file);
      setJobId(newJobId);
      setScreen("processing");
    } catch (err) {
      setErrorMessage(err.response?.data?.detail || "Upload failed. Please try again.");
    }
  }

  // App Flow Sec 3: "New Upload" returns to the empty Upload screen and
  // clears the current invoice from view -- this never deletes anything
  // server-side, it's purely local screen state.
  function handleNewUpload() {
    setScreen("upload");
    setJobId(null);
    setJob(null);
    setFile(null);
    setErrorMessage(null);
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1>TrustInvoice</h1>
        {screen !== "upload" && (
          <button type="button" className="new-upload-button" onClick={handleNewUpload}>
            New Upload
          </button>
        )}
      </header>
      <main>
        {screen === "upload" && <UploadScreen onUploaded={handleUploaded} />}
        {screen === "processing" && (
          <ProcessingScreen jobId={jobId} onDecided={handleDecided} onError={handleError} />
        )}
        {screen === "summary" && job && (
          <TrustCheckSummary job={job} onJobUpdated={setJob} onFinalized={handleFinalized} />
        )}
        {screen === "finalized" && job && (
          <FinalizedScreen job={job} onViewAudit={() => setScreen("audit")} />
        )}
        {screen === "audit" && job && (
          <AuditTrail jobId={job.id} onBack={() => setScreen("finalized")} />
        )}
        {screen === "error" && <ErrorState message={errorMessage} onRetry={handleRetry} />}
      </main>
    </div>
  );
}
