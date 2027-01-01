import { useEffect, useRef, useState } from "react";

/**
 * Drawing viewer. DXF previews are server-rendered SVG whose problem markers carry id="m<findingIndex>";
 * raster images use original-pixel overlays. PDF overlays use page-local PDF points.
 */
export default function Preview({
  preview,
  image,
  selected,
  selectedFinding,
  onSelect,
  pdfPageUrl,
}) {
  const [zoom, setZoom] = useState(1);
  const [activePage, setActivePage] = useState(1);
  const [pdfPageImage, setPdfPageImage] = useState("");
  const [pageError, setPageError] = useState("");
  const viewport = useRef();
  const svgHost = useRef();
  const isPdf = preview.source === "pdf";
  const pageCount = isPdf ? Math.max(1, preview.page_count || 1) : 1;
  const pageSizes = preview.page_sizes || image?.page_sizes || [];

  useEffect(() => {
    setActivePage(1);
    setPdfPageImage("");
    setPageError("");
  }, [preview.content, preview.source]);

  useEffect(() => {
    const page = selectedFinding?.page_number;
    if (isPdf && Number.isInteger(page) && page >= 1 && page <= pageCount) {
      setActivePage(page);
    }
  }, [selectedFinding?.page_number, isPdf, pageCount]);

  useEffect(() => {
    if (!isPdf || activePage === 1 || !pdfPageUrl) {
      setPdfPageImage("");
      setPageError("");
      return undefined;
    }

    let cancelled = false;
    let objectUrl = "";
    setPdfPageImage("");
    setPageError("");
    fetch(pdfPageUrl(activePage))
      .then((response) => {
        if (!response.ok) throw new Error(`Could not load PDF page ${activePage}.`);
        return response.blob();
      })
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob);
        if (cancelled) URL.revokeObjectURL(objectUrl);
        else setPdfPageImage(objectUrl);
      })
      .catch((error) => {
        if (!cancelled) setPageError(error.message);
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [activePage, isPdf, pdfPageUrl]);

  const changeZoom = (factor) => setZoom((z) => Math.min(6, Math.max(0.5, z * factor)));

  // Ctrl + scroll zooms; the listener must be non-passive to cancel the browser's page zoom.
  useEffect(() => {
    const el = viewport.current;
    const onWheel = (e) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      changeZoom(e.deltaY < 0 ? 1.15 : 1 / 1.15);
    };
    el?.addEventListener("wheel", onWheel, { passive: false });
    return () => el?.removeEventListener("wheel", onWheel);
  }, []);

  // Emphasise the selected marker inside the injected SVG.
  useEffect(() => {
    const svg = svgHost.current?.querySelector("svg");
    svg?.classList.toggle("has-hl", selected !== null);
    svg?.querySelectorAll(".mk").forEach((m) => m.classList.toggle("hl", m.id === `m${selected}`));
    if (selected !== null) {
      const target = svg?.querySelector(`#m${selected}`)
        || viewport.current?.querySelector(`.ov [data-finding="${selected}"]`);
      target?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    }
  }, [selected, preview, activePage, pdfPageImage]);

  const onSvgClick = (event) => {
    const marker = event.target.closest?.(".mk");
    if (marker) onSelect(Number(marker.id.slice(1)));
  };

  const matchesActivePage = (item) => !isPdf || item.page_number === activePage;
  const markers = (image?.markers || []).filter(matchesActivePage);
  const locations = (image?.locations || []).filter(matchesActivePage);
  const highlightPaths = (image?.highlight_paths || []).filter(matchesActivePage);
  const selectedHasMarker = markers.some((m) => m.finding === selected)
    || locations.some((m) => m.finding === selected)
    || highlightPaths.some((m) => m.finding === selected);

  let body;
  if (preview.type === "svg") {
    body = <div ref={svgHost} onClick={onSvgClick} dangerouslySetInnerHTML={{ __html: preview.content }} />;
  } else if (preview.type === "image") {
    const pageSize = isPdf
      ? pageSizes.find((size) => size.page_number === activePage)
      : null;
    const overlayWidth = pageSize?.width || image?.width;
    const overlayHeight = pageSize?.height || image?.height;
    const currentImage = isPdf && activePage > 1 ? pdfPageImage : preview.content;
    body = pageError ? (
      <div className="empty" role="alert">{pageError}</div>
    ) : !currentImage ? (
      <div className="empty">Loading PDF page {activePage}...</div>
    ) : (
      <div className={`pv-stage${selectedHasMarker ? " has-sel" : ""}`}>
        <img src={currentImage} alt={isPdf ? `PDF page ${activePage}` : "Drawing preview"} />
        {(markers.length > 0 || locations.length > 0 || highlightPaths.length > 0) && overlayWidth && overlayHeight && (
          <svg className="ov" viewBox={`0 0 ${overlayWidth} ${overlayHeight}`} preserveAspectRatio="none">
            {markers.map((m) => {
              const [x0, y0, x1, y1] = m.bbox;
              const tone = m.kind === "symbol" ? "sym" : m.low ? "low" : "ok";
              return (
                <rect key={`${m.kind}-${m.finding}`} data-finding={m.finding} x={x0} y={y0} width={Math.max(1, x1 - x0)}
                      height={Math.max(1, y1 - y0)}
                      className={`${tone}${m.finding === selected ? " sel" : ""}`}
                      onClick={() => onSelect(m.finding)} />
              );
            })}
            {highlightPaths.flatMap((marker) => marker.paths.map((path, pathIndex) => (
              <polyline
                key={`${marker.code}-${marker.finding}-${pathIndex}`}
                data-finding={marker.finding}
                points={path.map((point) => point.join(",")).join(" ")}
                className={`finding-path ${marker.severity.toLowerCase()}${marker.finding === selected ? " sel" : ""}`}
                onClick={() => onSelect(marker.finding)}
              />
            )))}
            {locations.map((location) => (
              <circle
                key={`location-${location.finding}`}
                data-finding={location.finding}
                cx={location.x}
                cy={location.y}
                r="7"
                className={`finding-location ${location.severity.toLowerCase()}${location.finding === selected ? " sel" : ""}`}
                onClick={() => onSelect(location.finding)}
              />
            ))}
          </svg>
        )}
      </div>
    );
  } else {
    body = <div className="empty">Preview unavailable</div>;
  }

  return (
    <section id="drawing-preview" className="card sticky">
      <div className="pv-bar">
        <h2>Drawing preview</h2>
        {isPdf && pageCount > 1 && (
          <div className="pdf-pages" aria-label="PDF page navigation">
            <button
              className="btn sm"
              onClick={() => setActivePage((page) => Math.max(1, page - 1))}
              disabled={activePage <= 1}
              aria-label="Previous PDF page"
            >
              Previous
            </button>
            <span>Page {activePage} of {pageCount}</span>
            <button
              className="btn sm"
              onClick={() => setActivePage((page) => Math.min(pageCount, page + 1))}
              disabled={activePage >= pageCount}
              aria-label="Next PDF page"
            >
              Next
            </button>
          </div>
        )}
        <button className="btn sm" onClick={() => changeZoom(1 / 1.25)} aria-label="Zoom out">&minus;</button>
        <button className="btn sm" onClick={() => setZoom(1)}>Fit</button>
        <button className="btn sm" onClick={() => changeZoom(1.25)} aria-label="Zoom in">+</button>
      </div>
      <div className="vp" ref={viewport}>
        <div className={`vp-inner${zoom === 1 ? " fit" : ""}`} style={zoom === 1 ? undefined : { width: `${zoom * 100}%` }}>
          {body}
        </div>
      </div>
      <div className="hint">
        Click a marker or a finding to locate it. Ctrl + scroll to zoom.
        {isPdf && " Finding locations and highlights are page-specific; items without a page or source coordinates are not placed."}
        {preview.type === "image" && markers.length > 0 && " Green boxes: parsed text; red: low OCR confidence."}
      </div>
    </section>
  );
}
