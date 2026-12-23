import { useEffect, useRef, useState } from "react";

// One page of the review document as an image (rendered by the backend), with
// a red box over the selected field. bbox and page size are in the same units,
// so percentages place the box at any display size.
export default function PdfViewer({ imageUrl, bbox, pageWidth, pageHeight }) {
  const boxRef = useRef(null);
  const [status, setStatus] = useState("loading");

  useEffect(() => setStatus("loading"), [imageUrl]);

  const showBox = status === "loaded" && bbox && pageWidth && pageHeight;

  useEffect(() => {
    if (showBox) boxRef.current?.scrollIntoView({ block: "center" });
  }, [showBox, bbox]);

  return (
    <div className="pdf-viewer">
      {status === "loading" && <p className="pdf-viewer-status">Opening document...</p>}
      {status === "error" && (
        <div className="pdf-viewer-error">
          <p>Could not load document.</p>
        </div>
      )}
      <div className="pdf-viewer-container">
        <div className="pdf-viewer-page">
          <img
            src={imageUrl}
            alt="Invoice page"
            onLoad={() => setStatus("loaded")}
            onError={() => setStatus("error")}
          />
          {showBox && (
            <div
              ref={boxRef}
              className="pdf-viewer-highlight"
              style={{
                left: `${(bbox.x / pageWidth) * 100}%`,
                top: `${(bbox.y / pageHeight) * 100}%`,
                width: `${(bbox.width / pageWidth) * 100}%`,
                height: `${(bbox.height / pageHeight) * 100}%`,
              }}
            />
          )}
        </div>
      </div>
    </div>
  );
}
