import { useEffect, useRef, useState } from "react";

/**
 * Drawing viewer. DXF previews are server-rendered SVG whose problem markers carry id="m<findingIndex>";
 * image/PDF previews are a PNG with an SVG overlay of detected text boxes (original-pixel coordinates).
 */
export default function Preview({ preview, image, selected, onSelect }) {
  const [zoom, setZoom] = useState(1);
  const viewport = useRef();
  const svgHost = useRef();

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
    if (!svg) return;
    svg.classList.toggle("has-hl", selected !== null);
    svg.querySelectorAll(".mk").forEach((m) => m.classList.toggle("hl", m.id === `m${selected}`));
    if (selected !== null) {
      svg.querySelector(`#m${selected}`)?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    }
  }, [selected, preview]);

  const onSvgClick = (event) => {
    const marker = event.target.closest?.(".mk");
    if (marker) onSelect(Number(marker.id.slice(1)));
  };

  const markers = image?.markers || [];
  const selectedHasBox = markers.some((m) => m.finding === selected);

  let body;
  if (preview.type === "svg") {
    body = <div ref={svgHost} onClick={onSvgClick} dangerouslySetInnerHTML={{ __html: preview.content }} />;
  } else if (preview.type === "image") {
    body = (
      <div className={`pv-stage${selectedHasBox ? " has-sel" : ""}`}>
        <img src={preview.content} alt="Drawing preview" />
        {markers.length > 0 && image.width && (
          <svg className="ov" viewBox={`0 0 ${image.width} ${image.height}`} preserveAspectRatio="none">
            {markers.map((m) => {
              const [x0, y0, x1, y1] = m.bbox;
              const tone = m.kind === "symbol" ? "sym" : m.low ? "low" : "ok";
              return (
                <rect key={`${m.kind}-${m.finding}`} x={x0} y={y0} width={Math.max(1, x1 - x0)}
                      height={Math.max(1, y1 - y0)}
                      className={`${tone}${m.finding === selected ? " sel" : ""}`}
                      onClick={() => onSelect(m.finding)} />
              );
            })}
          </svg>
        )}
      </div>
    );
  } else {
    body = <div className="empty">Preview unavailable</div>;
  }

  return (
    <section className="card sticky">
      <div className="pv-bar">
        <h2>Drawing preview</h2>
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
        {preview.type === "image" && markers.length > 0 && " Green boxes: parsed text; red: low OCR confidence."}
      </div>
    </section>
  );
}
