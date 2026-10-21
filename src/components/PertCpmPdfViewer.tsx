"use client";

import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { PDFDocumentLoadingTask, PDFPageProxy } from "pdfjs-dist";
import {
  canvasPixelRatio,
  clampZoom,
  CSS_PX_PER_PDF_POINT,
  fitHeightZoom,
  fitWidthZoom,
  pageAtScroll,
  pageLabel,
  pagesInView,
  scrollForPage,
  stripLayout,
  ZOOM_STEP,
  zoomAnchorScroll,
  zoomPercent,
} from "@/lib/pdf-strip";
import type { PageSize } from "@/lib/pdf-strip";
import "@/styles/dashboards/pert-cpm-pdf.css";

type Status = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; pages: PDFPageProxy[]; sizes: PageSize[] };
type Mode = "fit-height" | "fit-width" | "custom";
type Expanded = "none" | "fullscreen" | "fallback";

// pdf.js is loaded in the browser only, once, with its worker bundled next to it.
let pdfjsModule: Promise<typeof import("pdfjs-dist")> | null = null;
function loadPdfJs() {
  pdfjsModule ??= import("pdfjs-dist").then((pdfjs) => {
    pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
    return pdfjs;
  }, (error: unknown) => {
    pdfjsModule = null;
    throw error;
  });
  return pdfjsModule;
}

class FileProblem extends Error {}

async function fileProblem(response: Response): Promise<string> {
  if (response.status === 401) return "Your session has ended. Sign in again to view the PERT-CPM.";
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : "The PERT-CPM file could not be loaded.";
}

function pdfProblem(error: unknown): string {
  if (error instanceof FileProblem) return error.message;
  const name = (error as { name?: unknown } | null)?.name;
  if (name === "PasswordException") return "This PDF is password-protected, so it cannot be shown in the page.";
  if (name === "InvalidPDFException") return "This file could not be read as a PDF. It may be damaged.";
  return "The PDF could not be shown in the page.";
}

// One page of the strip. Its canvas is drawn only while the page is near the viewer, and drawn
// again (at the screen's pixel density) once a zoom has settled; until then the old one stretches.
function PdfPage({ page, index, width, height, zoom, settled, visible }: {
  page: PDFPageProxy; index: number; width: number; height: number; zoom: number; settled: boolean; visible: boolean;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const drawnZoom = useRef(0);

  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    if (!visible) {
      box.replaceChildren();
      drawnZoom.current = 0;
      return;
    }
    if (!settled || drawnZoom.current === zoom) return;
    const viewport = page.getViewport({ scale: zoom * CSS_PX_PER_PDF_POINT });
    const ratio = canvasPixelRatio(viewport.width, viewport.height, window.devicePixelRatio);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.floor(viewport.width * ratio));
    canvas.height = Math.max(1, Math.floor(viewport.height * ratio));
    const task = page.render({ canvas, viewport, transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] });
    let current = true;
    task.promise.then(() => {
      if (!current) return;
      box.replaceChildren(canvas);
      drawnZoom.current = zoom;
    }, (error: unknown) => {
      if (!current || (error as { name?: unknown } | null)?.name === "RenderingCancelledException") return;
      const problem = document.createElement("p");
      problem.className = "pp-page-problem";
      problem.textContent = "This page could not be drawn.";
      box.replaceChildren(problem);
    });
    return () => {
      current = false;
      task.cancel();
    };
  }, [page, zoom, settled, visible]);

  return (
    <div className="pp-page" style={{ width, height }} role="img" aria-label={`Page ${index + 1}`}>
      <span className="pp-page-number" aria-hidden="true">{index + 1}</span>
      <div ref={boxRef} className="pp-page-canvas" />
    </div>
  );
}

// The PERT-CPM PDF exactly as uploaded, its pages side by side in one horizontal strip (the
// schedule continues from page to page left to right). It opens fitted to the viewer's height, so
// it never scrolls vertically until the user zooms in. Drawn by pdf.js in the browser; nothing is
// read out of the file. The original file can always be downloaded.
export default function PertCpmPdfViewer({ url, filename }: { url: string; filename: string }) {
  const rootRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const scrollPos = useRef({ left: 0, top: 0 });
  const pendingScroll = useRef<{ left: number; top: number } | null>(null);
  const drag = useRef<{ id: number; x: number; y: number; left: number; top: number } | null>(null);
  const frame = useRef(0);
  const [status, setStatus] = useState<Status>({ kind: "loading" });
  const [mode, setMode] = useState<Mode>("fit-height");
  const [customZoom, setCustomZoom] = useState(1);
  const [view, setView] = useState({ left: 0, width: 0, height: 0 });
  const [settledZoom, setSettledZoom] = useState(1);
  const [dragging, setDragging] = useState(false);
  const [expanded, setExpanded] = useState<Expanded>("none");

  // Load the file through this app's server (the backend checks the user may see the project).
  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    let task: PDFDocumentLoadingTask | null = null;
    (async () => {
      try {
        const response = await fetch(url, { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new FileProblem(await fileProblem(response));
        const data = new Uint8Array(await response.arrayBuffer());
        const pdfjs = await loadPdfJs();
        if (cancelled) return;
        task = pdfjs.getDocument({ data });
        const doc = await task.promise;
        const pages = await Promise.all(Array.from({ length: doc.numPages }, (_, index) => doc.getPage(index + 1)));
        const sizes = pages.map((page) => {
          const viewport = page.getViewport({ scale: CSS_PX_PER_PDF_POINT });
          return { width: viewport.width, height: viewport.height };
        });
        if (!cancelled) setStatus({ kind: "ready", pages, sizes });
      } catch (error) {
        if (!cancelled) setStatus({ kind: "error", message: pdfProblem(error) });
      }
    })();
    return () => {
      cancelled = true;
      controller.abort();
      void task?.destroy();
    };
  }, [url]);

  const sizes = status.kind === "ready" ? status.sizes : [];
  const zoom = mode === "fit-height" ? fitHeightZoom(sizes, view.height) : mode === "fit-width" ? fitWidthZoom(sizes, view.width, view.height) : customZoom;
  const strip = stripLayout(sizes, zoom);
  const count = strip.pages.length;
  const current = pageAtScroll(strip, view.left, view.width);
  const nearby = new Set(pagesInView(strip, view.left, view.width, view.width));
  const scrollsVertically = strip.height > view.height + 0.5;

  // The viewer's size (it changes with the window and in fullscreen).
  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    const measure = () => setView((old) => ({ ...old, width: element.clientWidth, height: element.clientHeight }));
    const observer = new ResizeObserver(measure); // also reports the first size
    observer.observe(element);
    return () => observer.disconnect();
  }, [status.kind]);

  // Draw sharp pages only once a zoom has settled (zooming in steps or with the wheel is smooth).
  useEffect(() => {
    const timer = window.setTimeout(() => setSettledZoom(zoom), 160);
    return () => window.clearTimeout(timer);
  }, [zoom]);

  // After a zoom, keep the same place in view: the point that was asked for, or the same share of the strip.
  const lastZoom = useRef(zoom);
  useLayoutEffect(() => {
    const element = scrollRef.current;
    const old = lastZoom.current;
    lastZoom.current = zoom;
    if (!element || old === zoom) return;
    const target = pendingScroll.current ?? { left: zoomAnchorScroll(scrollPos.current.left, 0, old, zoom), top: zoomAnchorScroll(scrollPos.current.top, 0, old, zoom) };
    pendingScroll.current = null;
    element.scrollLeft = target.left;
    element.scrollTop = target.top;
  }, [zoom]);

  useEffect(() => () => cancelAnimationFrame(frame.current), []);

  function onScroll() {
    const element = scrollRef.current;
    if (!element) return;
    scrollPos.current = { left: element.scrollLeft, top: element.scrollTop };
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => setView((old) => (old.left === element.scrollLeft ? old : { ...old, left: element.scrollLeft })));
  }

  /** Zooms by a factor around a point of the viewer (its middle by default). */
  function zoomTo(next: number, anchorX = view.width / 2, anchorY = view.height / 2) {
    const element = scrollRef.current;
    const target = clampZoom(next);
    if (!element || target === zoom) return;
    pendingScroll.current = {
      left: zoomAnchorScroll(element.scrollLeft, anchorX, zoom, target),
      top: zoomAnchorScroll(element.scrollTop, anchorY, zoom, target),
    };
    setCustomZoom(target);
    setMode("custom");
  }

  function fit(next: Mode) {
    const element = scrollRef.current;
    const target = next === "fit-height" ? fitHeightZoom(sizes, view.height) : fitWidthZoom(sizes, view.width, view.height);
    // Fitted to the height, stay on the current page; the whole document starts at its left edge.
    const place = { left: next === "fit-height" ? stripLayout(sizes, target).pages[current]?.left ?? 0 : 0, top: 0 };
    if (element && target === zoom) element.scrollTo(place);
    else pendingScroll.current = place;
    setMode(next);
  }

  function goToPage(index: number) {
    const element = scrollRef.current;
    if (!element || count === 0) return;
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    element.scrollTo({ left: scrollForPage(strip, index, view.width), behavior: smooth ? "smooth" : "auto" });
  }

  // The mouse wheel scrolls sideways along the schedule (Ctrl+wheel or a pinch zooms). At either
  // end the page itself scrolls on. A native listener, because React's wheel listener is passive.
  const onWheel = useEffectEvent((event: WheelEvent) => {
    const element = scrollRef.current;
    if (!element) return;
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? element.clientWidth : 1;
    if (event.ctrlKey || event.metaKey) {
      event.preventDefault();
      const box = element.getBoundingClientRect();
      zoomTo(zoom * Math.exp(Math.max(-1, Math.min(1, -event.deltaY * unit * 0.002))), event.clientX - box.left, event.clientY - box.top);
      return;
    }
    if (event.shiftKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return; // already sideways
    const delta = event.deltaY * unit;
    const end = element.scrollWidth - element.clientWidth;
    if ((delta < 0 && element.scrollLeft <= 0) || (delta > 0 && element.scrollLeft >= end - 1)) return;
    event.preventDefault();
    element.scrollLeft += delta;
  });

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    const listener = (event: WheelEvent) => onWheel(event);
    element.addEventListener("wheel", listener, { passive: false });
    return () => element.removeEventListener("wheel", listener);
  }, [status.kind]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const element = scrollRef.current;
    if (!element || event.altKey || event.ctrlKey || event.metaKey) return;
    const step = Math.max(40, view.width * 0.2);
    const actions: Record<string, () => void> = {
      ArrowRight: () => element.scrollBy({ left: step }),
      ArrowLeft: () => element.scrollBy({ left: -step }),
      PageDown: () => goToPage(current + 1),
      PageUp: () => goToPage(current - 1),
      Home: () => goToPage(0),
      End: () => goToPage(count - 1),
      "+": () => zoomTo(zoom * ZOOM_STEP),
      "=": () => zoomTo(zoom * ZOOM_STEP),
      "-": () => zoomTo(zoom / ZOOM_STEP),
      "0": () => fit("fit-height"),
    };
    const action = actions[event.key];
    if (!action) return;
    event.preventDefault();
    action();
  }

  // Click and drag to pan (mouse only; touch screens scroll natively).
  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    const element = scrollRef.current;
    if (!element || event.pointerType !== "mouse" || event.button !== 0) return;
    const box = element.getBoundingClientRect();
    if (event.clientX - box.left >= element.clientWidth || event.clientY - box.top >= element.clientHeight) return; // on a scrollbar
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, left: element.scrollLeft, top: element.scrollTop };
    element.setPointerCapture(event.pointerId);
    setDragging(true);
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const element = scrollRef.current;
    const start = drag.current;
    if (!element || !start || start.id !== event.pointerId) return;
    element.scrollLeft = start.left - (event.clientX - start.x);
    element.scrollTop = start.top - (event.clientY - start.y);
  }

  function endDrag(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
  }

  // Fullscreen through the Fullscreen API; where the browser refuses it, the viewer fills the window instead.
  async function toggleFullscreen() {
    if (expanded === "fullscreen") return void document.exitFullscreen().catch(() => setExpanded("none"));
    if (expanded === "fallback") return setExpanded("none");
    const root = rootRef.current;
    if (root && document.fullscreenEnabled && typeof root.requestFullscreen === "function") {
      try {
        await root.requestFullscreen();
        return;
      } catch {
        // Not allowed here (for example inside a frame): fill the window instead.
      }
    }
    setExpanded("fallback");
  }

  useEffect(() => {
    const sync = () => setExpanded((old) => (document.fullscreenElement && document.fullscreenElement === rootRef.current ? "fullscreen" : old === "fullscreen" ? "none" : old));
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);

  useEffect(() => {
    if (expanded !== "fallback") return;
    const close = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setExpanded("none");
    };
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    document.addEventListener("keydown", close);
    return () => {
      document.body.style.overflow = overflow;
      document.removeEventListener("keydown", close);
    };
  }, [expanded]);

  const ready = status.kind === "ready";
  return (
    <div ref={rootRef} className={`pp-viewer${expanded === "fallback" ? " is-expanded" : ""}`}>
      <div className="pp-toolbar" role="toolbar" aria-label="PERT-CPM viewer controls">
        <div className="pp-group">
          <button type="button" className="pp-button" onClick={() => goToPage(current - 1)} disabled={!ready || current === 0} aria-label="Previous page">‹</button>
          <span className="pp-page-label" aria-live="polite">{ready ? pageLabel(strip, view.left, view.width) : status.kind === "loading" ? "Loading…" : "Not shown"}</span>
          <button type="button" className="pp-button" onClick={() => goToPage(current + 1)} disabled={!ready || current >= count - 1} aria-label="Next page">›</button>
        </div>
        {count > 1 && (
          <div className="pp-group pp-pages" aria-label="Go to page">
            {strip.pages.map((_, index) => (
              <button key={index} type="button" className={`pp-button pp-page-button${index === current ? " is-current" : ""}`} onClick={() => goToPage(index)} aria-label={`Go to page ${index + 1}`} aria-current={index === current ? "page" : undefined}>
                {index + 1}
              </button>
            ))}
          </div>
        )}
        <div className="pp-group">
          <button type="button" className="pp-button" onClick={() => zoomTo(zoom / ZOOM_STEP)} disabled={!ready} aria-label="Zoom out">−</button>
          <span className="pp-zoom">{ready ? zoomPercent(zoom) : "—"}</span>
          <button type="button" className="pp-button" onClick={() => zoomTo(zoom * ZOOM_STEP)} disabled={!ready} aria-label="Zoom in">+</button>
          <button type="button" className={`pp-button${mode === "fit-height" ? " is-current" : ""}`} onClick={() => fit("fit-height")} disabled={!ready} aria-pressed={mode === "fit-height"}>Fit height</button>
          <button type="button" className={`pp-button${mode === "fit-width" ? " is-current" : ""}`} onClick={() => fit("fit-width")} disabled={!ready} aria-pressed={mode === "fit-width"}>Whole document</button>
          <button type="button" className="pp-button" onClick={() => zoomTo(1)} disabled={!ready}>100%</button>
        </div>
        <div className="pp-group pp-end">
          <button type="button" className="pp-button" onClick={toggleFullscreen} aria-pressed={expanded !== "none"}>{expanded === "none" ? "Fullscreen" : "Exit fullscreen"}</button>
          <a className="pp-download" href={url} download={filename}>Download original file</a>
        </div>
      </div>

      {status.kind === "loading" && <div className="pp-state" role="status">Loading the PERT-CPM…</div>}
      {status.kind === "error" && (
        <div className="pp-state" role="alert">
          <p><strong>{status.message}</strong></p>
          <p>Use “Download original file” above to open it.</p>
        </div>
      )}
      {ready && (
        <div
          ref={scrollRef}
          className={`pp-scroll${dragging ? " is-dragging" : ""}`}
          style={{ overflowY: scrollsVertically ? "auto" : "hidden" }}
          tabIndex={0}
          role="region"
          aria-label={`${filename}: ${count} ${count === 1 ? "page" : "pages"} side by side. Use the arrow keys or drag to move along the schedule.`}
          onScroll={onScroll}
          onKeyDown={onKeyDown}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
        >
          <div className="pp-strip" style={{ width: strip.width, height: strip.height }}>
            {status.pages.map((page, index) => (
              <PdfPage
                key={index}
                page={page}
                index={index}
                width={strip.pages[index].width}
                height={strip.pages[index].height}
                zoom={zoom}
                settled={settledZoom === zoom}
                visible={nearby.has(index)}
              />
            ))}
          </div>
        </div>
      )}
      {expanded === "fallback" && <p className="pp-hint">Press Esc or “Exit fullscreen” to return to the page.</p>}
    </div>
  );
}
