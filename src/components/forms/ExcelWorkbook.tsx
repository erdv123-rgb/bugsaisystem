"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

// Window around the sheets drawn by ExcelSheetView, laid out like Excel's: the sheet scrolls in
// the box, sheet tabs and the zoom bar sit along the bottom. Each sheet opens at its saved zoom.

type SheetTab = { name: string; zoom: number; /** Sheet width in px at 100%. */ width: number; content: ReactNode };

const MIN_ZOOM = 10;
const MAX_ZOOM = 400;

/** initialSheet: the sheet's tab shown first (else the first sheet), e.g. the SWA month that was read. */
export default function ExcelWorkbook({ sheets, initialSheet }: { sheets: SheetTab[]; initialSheet?: string }) {
  const [active, setActive] = useState(() => Math.max(0, sheets.findIndex((tab) => tab.name === initialSheet)));
  const [zooms, setZooms] = useState(() => sheets.map((sheet) => sheet.zoom));
  const scroll = useRef<HTMLDivElement>(null);
  const tabs = useRef<HTMLDivElement>(null);
  // The open sheet's tab is kept in view in the tab row (it may be far right, e.g. the latest month).
  useEffect(() => {
    const row = tabs.current;
    const tab = row?.children[active] as HTMLElement | undefined;
    if (row && tab) row.scrollLeft = Math.max(0, tab.offsetLeft - row.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2);
  }, [active]);
  const sheet = sheets[active];
  const zoom = zooms[active];
  const setZoom = (value: number) => {
    const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round(value)));
    setZooms((list) => list.map((z, i) => (i === active ? next : z)));
  };
  // Fits the sheet (plus the row-number column) to the box's width.
  const fitWidth = () => {
    const box = scroll.current;
    if (box) setZoom(Math.floor((box.clientWidth / (sheet.width + 40)) * 100));
  };

  return (
    <div className="xlsx-window">
      <div className="xlsx-scroll" ref={scroll} tabIndex={0} aria-label={`${sheet.name} (scrollable)`}>
        <div className="xlsx-zoom" style={{ zoom: zoom / 100 }}>{sheet.content}</div>
      </div>
      <div className="xlsx-status no-print">
        <div className="xlsx-tabs" role="tablist" aria-label="Sheets" ref={tabs}>
          {sheets.map((tab, i) => (
            <button key={tab.name} type="button" role="tab" aria-selected={i === active} className={i === active ? "xlsx-tab active" : "xlsx-tab"} onClick={() => setActive(i)}>{tab.name}</button>
          ))}
        </div>
        <div className="xlsx-zoombar">
          <button type="button" onClick={fitWidth}>Fit width</button>
          <button type="button" aria-label="Zoom out" onClick={() => setZoom(zoom - 10)}>−</button>
          <input type="range" min={MIN_ZOOM} max={MAX_ZOOM} value={zoom} aria-label="Zoom" onChange={(e) => setZoom(Number(e.target.value))} />
          <button type="button" aria-label="Zoom in" onClick={() => setZoom(zoom + 10)}>+</button>
          <button type="button" className="xlsx-zoom-value" title="Reset to 100%" onClick={() => setZoom(100)}>{zoom}%</button>
        </div>
      </div>
    </div>
  );
}
