// Plain-language message + "Try Again", which retries the same file without
// forcing a re-upload (App Flow Journey 3 / Sec 7). Shown for both a
// backend job status of "error" and a polling/network failure -- App.jsx
// routes both here.
export default function ErrorState({ message, onRetry }) {
  return (
    <div className="screen error-state">
      <h2>Something went wrong</h2>
      <p className="error-message">{message}</p>
      <button type="button" onClick={onRetry}>
        Try Again
      </button>
    </div>
  );
}
