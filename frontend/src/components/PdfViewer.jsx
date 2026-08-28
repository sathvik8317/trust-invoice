import { useEffect, useRef, useState } from "react";
import NutrientViewer from "@nutrient-sdk/viewer";

// Confirmed pattern -- CLAUDE.md Sec 5 / Phase 0 spike: `session`, not
// `publishableKey`; `useCDN: true` is required under a Vite dev bundle or
// load() throws on asset-path auto-detection.
//
// Lifecycle: NutrientViewer.load() marks a container "in use" as soon as it
// starts; a second load() on that same container is rejected ("Configuration#
// container is already used..."). And `NutrientViewer.unload()` -- the
// documented way to free a container -- tears the SHARED WASM worker down
// asynchronously with no completion signal. Every variant tried here of
// "unload the old instance so we can move on" broke something: an inline
// unload stalled the very next load (permanent blank skeleton); a deferred
// / timer-driven unload fired later and blanked whatever viewer happened
// to be mounted by then (fields opening for some rows, staying blank for
// others). There is effectively no safe moment to call unload() while the
// app can still open another viewer. So:
//
//   * The container <div> is keyed on documentUrl. Every distinct document
//     (the resolved-preview URL gets a new ?v= token on each saved
//     correction) loads into a brand-new DOM node -- never a reused one,
//     so "container already in use" can't fire.
//   * unload() is NEVER called. When React removes a container (drawer
//     close, or the keyed node on a documentUrl change) the SDK's own
//     container-removal detection cleans that instance up. It does log a
//     `Cannot read properties of null` from its resize observer as the
//     node goes -- noisy but harmless, and far better than a viewer that
//     silently stops rendering.
//   * StrictMode's dev-only mount -> cleanup -> remount still double-runs
//     the load effect against one node. The `if (cancelled) return` guard
//     *before* load() skips the ghost cycle's load entirely (its cleanup
//     always runs before its queued .then()), so only the real cycle loads.
//
// Slow-load handling (item 6): a 30s timer runs alongside the load. If it
// fires while still "loading", a "taking longer than expected" message with
// its own Retry replaces the "Opening document..." text -- Retry only bumps
// retryToken, re-running this same load effect against the same
// documentUrl. It never touches extraction, upload, or job state.
const SLOW_LOAD_MS = 30000;

// Direct in-Viewer highlight (item 5): a read-only RectangleAnnotation,
// created via the confirmed Instance#create API and brought into view via
// Instance#jumpAndZoomToRect (both verified present in the installed
// @nutrient-sdk/viewer 1.17.0 type definitions before this was written).
// Never exported/persisted -- it only ever exists in this Instance's
// in-memory session state, so it cannot modify the source PDF. `flags`
// block every user-driven way to move, resize, or delete it via the
// Viewer's own UI.
//
// Coordinate mapping: Nutrient's Instance#pageInfoForIndex page space uses
// the same top-left origin as DWS's bbox (confirmed in the SDK's own docs:
// "coordinates are in the PDF page space with the origin being on the top
// left"), so converting between them is a plain ratio scale by each side's
// own page width/height -- the same technique the previous standalone bbox
// preview already used (CSS-percentage against DWS's page size), just
// targeting Nutrient's real page-space dimensions instead of a CSS box. No
// axis flip, no invented transform.
const HIGHLIGHT_FLAGS = ["noPrint", "noZoom", "noRotate", "locked", "lockedContents", "readOnly"];

// Target on-screen outline thickness, in CSS pixels, held constant no
// matter how far jumpAndZoomToRect zooms in. strokeWidth is in PDF page
// points, which render at roughly `points * zoomLevel` px -- so the
// page-space width has to be divided back out by the live zoom. A fixed
// small strokeWidth (the old approach) renders thick at the heavy zoom
// this always jumps to.
const HIGHLIGHT_SCREEN_PX = 0.75;

function strokeForZoom(zoom) {
  return zoom && zoom > 0 ? HIGHLIGHT_SCREEN_PX / zoom : HIGHLIGHT_SCREEN_PX;
}

export default function PdfViewer({ documentUrl, pageIndex, bbox, dwsPageWidth, dwsPageHeight }) {
  const containerRef = useRef(null);
  const opRef = useRef(Promise.resolve());
  const instanceRef = useRef(null);
  const highlightIdRef = useRef(null);
  const highlightAnnotationRef = useRef(null);
  const [status, setStatus] = useState("loading");
  const [errorDetail, setErrorDetail] = useState(null);
  const [slow, setSlow] = useState(false);
  const [retryToken, setRetryToken] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const container = containerRef.current;

    setStatus("loading");
    setErrorDetail(null);
    setSlow(false);
    instanceRef.current = null;
    highlightIdRef.current = null;
    highlightAnnotationRef.current = null;

    const slowTimer = setTimeout(() => {
      if (!cancelled) setSlow(true);
    }, SLOW_LOAD_MS);

    opRef.current = opRef.current
      .catch(() => {}) // a previous cycle's failure must not block this one from starting
      .then(() => {
        if (cancelled) return undefined; // ghost cycle -- never touch the container
        return NutrientViewer.load({
          container,
          session: import.meta.env.VITE_NUTRIENT_PUBLISHABLE_KEY,
          document: documentUrl,
          useCDN: true,
        }).then((instance) => {
          // Superseded mid-load (documentUrl changed, or the drawer closed,
          // before this settled). Leave it -- React has already dropped
          // this cycle's keyed container node, and calling unload() here
          // would stall whatever load replaced it (see the lifecycle note).
          if (cancelled) return;
          instanceRef.current = instance;
          setStatus("loaded");
        });
      })
      .catch((err) => {
        console.error("PdfViewer failed to load:", err);
        if (!cancelled) {
          setStatus("error");
          setErrorDetail(err?.message || String(err));
        }
      })
      .finally(() => {
        // The timer must not fire after this cycle has already settled --
        // otherwise a load that succeeded (or failed) well under 30s would
        // still flash the "taking longer than expected" message later.
        clearTimeout(slowTimer);
      });

    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
      // No NutrientViewer.unload() -- see the lifecycle note. React removes
      // the container (keyed node on a documentUrl change, or the whole
      // component on drawer close) and the SDK self-cleans that instance.
      instanceRef.current = null;
    };
  }, [documentUrl, retryToken]);

  // Re-applies the highlight whenever the loaded instance is ready or the
  // target field changes. Removes any previous highlight first so
  // switching fields never leaves an orphaned rectangle on the page.
  useEffect(() => {
    if (status !== "loaded") return undefined;
    const instance = instanceRef.current;
    if (!instance) return undefined;

    let cancelled = false;

    async function applyHighlight() {
      if (highlightIdRef.current) {
        try {
          await instance.delete(highlightIdRef.current);
        } catch {
          // already gone (e.g. instance was torn down) -- nothing to clean up
        }
        highlightIdRef.current = null;
        highlightAnnotationRef.current = null;
      }

      if (pageIndex == null || !bbox || !dwsPageWidth || !dwsPageHeight) return;

      const pageInfo = instance.pageInfoForIndex(pageIndex);
      if (!pageInfo) return;

      const scaleX = pageInfo.width / dwsPageWidth;
      const scaleY = pageInfo.height / dwsPageHeight;
      const rect = new NutrientViewer.Geometry.Rect({
        left: bbox.x * scaleX,
        top: bbox.y * scaleY,
        width: bbox.width * scaleX,
        height: bbox.height * scaleY,
      });

      const annotation = new NutrientViewer.Annotations.RectangleAnnotation({
        pageIndex,
        boundingBox: rect,
        strokeColor: NutrientViewer.Color.RED,
        strokeWidth: strokeForZoom(instance.currentZoomLevel),
        flags: HIGHLIGHT_FLAGS,
      });

      const created = await instance.create(annotation);
      if (cancelled) {
        // The selected field changed again while this was in flight --
        // don't leave it behind for the field that's now showing.
        if (created?.[0]?.id) await instance.delete(created[0].id);
        return;
      }
      highlightIdRef.current = created?.[0]?.id ?? null;
      highlightAnnotationRef.current = created?.[0] ?? null;
      instance.jumpAndZoomToRect(pageIndex, rect);
      // jumpAndZoomToRect settles on a new (much higher) zoom
      // asynchronously -- currentZoomLevel is still the pre-jump value
      // right here. Re-thin the outline against the real zoom once it has
      // landed, again a moment later as a fallback, and on every later
      // zoom the reviewer does. Same color/coords/page -- only the
      // page-space stroke width tracks zoom.
      applyStrokeForZoom(instance.currentZoomLevel);
      for (const delay of [250, 700]) {
        setTimeout(() => {
          if (!cancelled) applyStrokeForZoom(instance.currentZoomLevel);
        }, delay);
      }
      try {
        instance.addEventListener("viewState.zoom.change", applyStrokeForZoom);
        zoomListener = applyStrokeForZoom;
      } catch {
        // event unsupported on this SDK build -- the timed re-thins above
        // still handle the post-jump zoom; live zooming just won't track.
      }
    }

    function applyStrokeForZoom(zoom) {
      const current = highlightAnnotationRef.current;
      if (!current) return;
      const next = current.set("strokeWidth", strokeForZoom(zoom));
      highlightAnnotationRef.current = next;
      instance.update(next).catch(() => {});
    }

    let zoomListener = null;
    applyHighlight();

    return () => {
      cancelled = true;
      if (zoomListener) {
        try {
          instance.removeEventListener("viewState.zoom.change", zoomListener);
        } catch {
          // instance already torn down -- nothing to detach
        }
      }
    };
  }, [status, pageIndex, bbox, dwsPageWidth, dwsPageHeight]);

  return (
    <div className="pdf-viewer">
      {status === "loading" && !slow && <p className="pdf-viewer-status">Opening document...</p>}

      {status === "loading" && slow && (
        <div className="pdf-viewer-slow">
          <p>The document is taking longer than expected.</p>
          <button type="button" onClick={() => setRetryToken((n) => n + 1)}>
            Try opening again
          </button>
        </div>
      )}

      {status === "error" && (
        <div className="pdf-viewer-error">
          <p>
            Could not load document.
            {import.meta.env.DEV && errorDetail ? ` (${errorDetail})` : ""}
          </p>
          <button type="button" onClick={() => setRetryToken((n) => n + 1)}>
            Retry
          </button>
        </div>
      )}

      {/* Keyed on documentUrl: when the resolved-preview URL changes after
          a correction, React swaps in a brand-new container node so the
          next NutrientViewer.load() gets a pristine element. The SDK marks
          a container "in use" for the life of an instance and a second
          load() on the same node is rejected outright ("Configuration#
          container is already used..."); a fresh node sidesteps that and
          the async-teardown race the SDK's own docs warn about. */}
      <div key={documentUrl} ref={containerRef} className="pdf-viewer-container" />
    </div>
  );
}
