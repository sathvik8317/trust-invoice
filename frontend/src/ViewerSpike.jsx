import { useEffect, useRef, useState } from "react";
import NutrientViewer from "@nutrient-sdk/viewer";

// Phase 0 spike only: proves PDF file -> FastAPI -> browser -> NutrientViewer.load()
// renders. Replaced by the real PdfViewer component (with bbox highlighting) in
// Phase 9.
export default function ViewerSpike() {
  const containerRef = useRef(null);
  const key = import.meta.env.VITE_NUTRIENT_PUBLISHABLE_KEY;
  const [status, setStatus] = useState("loading");

  useEffect(() => {
    // StrictMode double-invokes this effect in dev (mount -> cleanup -> remount).
    // NutrientViewer.load() is async, so cleanup can fire before it resolves;
    // calling unload() on a not-yet-initialized container throws inside the SDK.
    // Track whether load actually finished before ever calling unload.
    let cancelled = false;
    let loaded = false;
    const container = containerRef.current;

    NutrientViewer.load({
      container,
      session: key,
      document: "/api/spike/sample-invoice",
      useCDN: true,
    })
      .then(() => {
        loaded = true;
        if (cancelled) {
          NutrientViewer.unload(container);
        } else {
          setStatus("loaded");
        }
      })
      .catch((err) => {
        console.error(err);
        if (!cancelled) setStatus("error: " + err.message);
      });

    return () => {
      cancelled = true;
      if (loaded) {
        NutrientViewer.unload(container);
      }
    };
  }, []);

  return (
    <div>
      <p data-testid="viewer-status">Viewer status: {status}</p>
      <div ref={containerRef} style={{ width: "800px", height: "1000px" }} />
    </div>
  );
}
