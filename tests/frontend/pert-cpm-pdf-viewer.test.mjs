import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  canvasPixelRatio,
  clampZoom,
  CSS_PX_PER_PDF_POINT,
  fitHeightZoom,
  fitWidthZoom,
  MAX_CANVAS_PIXELS,
  MAX_ZOOM,
  MIN_ZOOM,
  pageAtScroll,
  pageLabel,
  pagesInView,
  scrollForPage,
  stripLayout,
  zoomAnchorScroll,
  zoomPercent,
} from "../../src/lib/pdf-strip.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
// A3 landscape: 1190.55 x 841.89 points.
const A3 = { width: 1190.55 * CSS_PX_PER_PDF_POINT, height: 841.89 * CSS_PX_PER_PDF_POINT };
const FIVE_A3 = Array.from({ length: 5 }, () => A3);

describe("PERT-CPM PDF strip: zoom", () => {
  it("fits each page's height to the viewer, so it never scrolls vertically", () => {
    const zoom = fitHeightZoom(FIVE_A3, 600);
    assert.ok(Math.abs(A3.height * zoom - 600) < 1e-9);
    const strip = stripLayout(FIVE_A3, zoom);
    assert.ok(strip.height <= 600, `${strip.height}`);
    assert.ok(strip.height >= 599);
    for (const page of strip.pages) assert.ok(page.height <= 600);
  });

  it("fits the tallest page when the pages differ in height", () => {
    const sizes = [{ width: 800, height: 400 }, { width: 800, height: 1000 }];
    assert.equal(fitHeightZoom(sizes, 500), 0.5);
    assert.equal(stripLayout(sizes, 0.5).height, 500);
  });

  it("fits the whole document to the width without overflowing the height", () => {
    const zoom = fitWidthZoom(FIVE_A3, 1000, 600);
    const strip = stripLayout(FIVE_A3, zoom);
    assert.ok(strip.width <= 1000 && strip.width >= 995, `${strip.width}`);
    assert.ok(strip.height <= 600);
    // A single tall page is limited by the height instead.
    assert.equal(fitWidthZoom([{ width: 100, height: 1000 }], 1000, 500), 0.5);
  });

  it("stays within its limits and falls back to 100% without a size", () => {
    assert.equal(clampZoom(100), MAX_ZOOM);
    assert.equal(clampZoom(0.0001), MIN_ZOOM);
    assert.equal(clampZoom(Number.NaN), 1);
    assert.equal(fitHeightZoom([], 600), 1);
    assert.equal(fitHeightZoom(FIVE_A3, 0), 1);
    assert.equal(fitWidthZoom([], 1000, 600), 1);
  });

  it("measures 100% as the page's actual size in CSS pixels", () => {
    assert.equal(CSS_PX_PER_PDF_POINT, 96 / 72);
    assert.equal(zoomPercent(1), "100%");
    assert.equal(zoomPercent(0.4567), "46%");
  });

  it("keeps the point under the cursor in place when zooming", () => {
    // The point 300px into the viewer at scroll 1000 is strip x = 1300; at double zoom it is 2600.
    assert.equal(zoomAnchorScroll(1000, 300, 1, 2), 2300);
    assert.equal(zoomAnchorScroll(1000, 300, 2, 1), 350);
    assert.equal(zoomAnchorScroll(0, 500, 2, 1), 0); // never before the start
  });
});

describe("PERT-CPM PDF strip: page offsets", () => {
  it("places the pages side by side in page order with no gaps", () => {
    const sizes = [{ width: 100, height: 50 }, { width: 150, height: 60 }, { width: 80, height: 40 }];
    const strip = stripLayout(sizes, 2);
    assert.deepEqual(strip.pages, [
      { left: 0, width: 200, height: 100 },
      { left: 200, width: 300, height: 120 },
      { left: 500, width: 160, height: 80 },
    ]);
    assert.equal(strip.width, 660);
    assert.equal(strip.height, 120);
  });

  it("rounds page sizes down so fitted pages never overflow the viewer", () => {
    const strip = stripLayout([{ width: 10.9, height: 10.9 }, { width: 10.9, height: 10.9 }], 1);
    assert.deepEqual(strip.pages.map((page) => page.left), [0, 10]);
    assert.equal(strip.height, 10);
  });

  it("scrolls to a page's left edge, never past the end of the strip", () => {
    const strip = stripLayout([{ width: 500, height: 100 }, { width: 500, height: 100 }, { width: 500, height: 100 }], 1);
    assert.equal(scrollForPage(strip, 0, 400), 0);
    assert.equal(scrollForPage(strip, 1, 400), 500);
    assert.equal(scrollForPage(strip, 2, 400), 1000);
    assert.equal(scrollForPage(strip, 2, 800), 700); // the last page is fully in view
    assert.equal(scrollForPage(strip, 9, 400), 1000);
    assert.equal(scrollForPage(strip, -1, 400), 0);
  });

  it("draws only the pages in or next to the viewer", () => {
    const strip = stripLayout(Array.from({ length: 5 }, () => ({ width: 1000, height: 100 })), 1);
    assert.deepEqual(pagesInView(strip, 0, 800, 0), [0]);
    assert.deepEqual(pagesInView(strip, 1500, 800, 0), [1, 2]);
    assert.deepEqual(pagesInView(strip, 1500, 800, 800), [0, 1, 2, 3]);
    assert.deepEqual(pagesInView(strip, 0, 0, 0), []); // not measured yet
  });

  it("draws sharply on high-DPI screens but caps very large canvases", () => {
    assert.equal(canvasPixelRatio(1000, 700, 2), 2);
    assert.equal(canvasPixelRatio(1000, 700, 0), 1);
    const ratio = canvasPixelRatio(6000, 4000, 2);
    assert.ok(ratio < 2);
    assert.ok(Math.abs(6000 * 4000 * ratio * ratio - MAX_CANVAS_PIXELS) < 1);
  });
});

describe("PERT-CPM PDF strip: page indicator", () => {
  const strip = stripLayout(Array.from({ length: 5 }, () => ({ width: 1000, height: 100 })), 1);

  it("shows the page under the middle of the viewer", () => {
    assert.equal(pageAtScroll(strip, 0, 800), 0);
    assert.equal(pageLabel(strip, 0, 800), "Page 1 of 5");
    assert.equal(pageAtScroll(strip, 700, 800), 1); // middle at 1100
    assert.equal(pageLabel(strip, 700, 800), "Page 2 of 5");
    assert.equal(pageAtScroll(strip, 2600, 800), 3); // middle at 3000: the start of page 4
  });

  it("shows the last page at the end of the strip, even when it is narrow", () => {
    const narrowLast = stripLayout([{ width: 1000, height: 100 }, { width: 1000, height: 100 }, { width: 200, height: 100 }], 1);
    assert.equal(pageAtScroll(narrowLast, 1400, 800), 2);
    assert.equal(pageLabel(narrowLast, 1400, 800), "Page 3 of 3");
    assert.equal(pageAtScroll(strip, 4200, 800), 4);
  });

  it("says when the whole document is in view, and handles one page or none", () => {
    assert.equal(pageLabel(strip, 0, 5000), "All 5 pages");
    const one = stripLayout([{ width: 1000, height: 100 }], 1);
    assert.equal(pageLabel(one, 0, 2000), "Page 1 of 1");
    assert.equal(pageLabel(one, 100, 800), "Page 1 of 1");
    assert.equal(pageLabel(stripLayout([], 1), 0, 800), "");
  });
});

describe("PERT-CPM PDF viewer wiring", () => {
  const viewer = source("src/components/PertCpmPdfViewer.tsx");

  it("draws the PDF with a pinned pdf.js and its bundled worker, in the browser only", () => {
    const pkg = JSON.parse(source("package.json"));
    assert.match(pkg.dependencies["pdfjs-dist"], /^\d+\.\d+\.\d+$/);
    assert.match(viewer, /^"use client";/);
    assert.match(viewer, /import\("pdfjs-dist"\)/);
    assert.doesNotMatch(viewer, /^import (?!type )[^;]* from "pdfjs-dist";/m); // types only, never on the server
    assert.match(viewer, /workerSrc = new URL\("pdfjs-dist\/build\/pdf\.worker\.min\.mjs", import\.meta\.url\)/);
    assert.match(viewer, /pdfjs\.getDocument\(\{ data \}\)/);
  });

  it("loads the file through this app's authenticated file routes", () => {
    assert.match(viewer, /await fetch\(url, \{ cache: "no-store", signal: controller\.signal \}\)/);
    assert.match(source("src/components/PertCpmViewer.tsx"), /const url = pertCpmFileUrl\(projectId\);/);
    assert.match(source("src/components/PertCpmRevisions.tsx"), /const fileUrl = revisionFileUrl\(projectId, revision\.id\);/);
  });

  it("is used for PDF baselines and revisions; images and other files keep their views", () => {
    const baseline = source("src/components/PertCpmViewer.tsx");
    assert.match(baseline, /\{kind === "pdf" && <PertCpmPdfViewer/);
    assert.match(baseline, /\{kind === "image" && <img className="pd-pert-image"/);
    assert.match(baseline, /"Download original file"/);
    const revisions = source("src/components/PertCpmRevisions.tsx");
    assert.match(revisions, /\{open && kind === "pdf" && <div className="pr-file"><PertCpmPdfViewer/);
    assert.match(revisions, /\{open && kind === "image" && <div className="pr-file"><img/);
    assert.match(revisions, /\{kind !== "download" && \(/);
  });

  it("offers the controls, fullscreen with a fallback, and always the original file", () => {
    for (const label of ["Zoom out", "Zoom in", "Fit height", "Whole document", "100%", "Previous page", "Next page", "Go to page", "Fullscreen"]) {
      assert.ok(viewer.includes(label), label);
    }
    assert.match(viewer, /requestFullscreen\(\)/);
    assert.match(viewer, /setExpanded\("fallback"\)/);
    assert.match(viewer, /addEventListener\("wheel", listener, \{ passive: false \}\)/);
    assert.match(viewer, /setPointerCapture/);
    // The download link sits in the toolbar, outside the loading, error and ready states.
    assert.match(viewer, /<a className="pp-download" href=\{url\} download=\{filename\}>Download original file<\/a>\s*<\/div>\s*<\/div>\s*\{status\.kind === "loading"/);
  });

  it("is a fixed-height viewer that only scrolls vertically when zoomed in", () => {
    const css = source("src/styles/dashboards/pert-cpm-pdf.css");
    assert.match(css, /\.pp-viewer \{[^}]*height: 75vh;/);
    assert.match(css, /\.pp-scroll \{[^}]*overflow-x: scroll;/);
    assert.match(viewer, /overflowY: scrollsVertically \? "auto" : "hidden"/);
    assert.match(viewer, /useState<Mode>\("fit-height"\)/);
  });

  it("is open to everyone who can see the project (no role checks in the viewer)", () => {
    assert.doesNotMatch(viewer, /role ===|canUpload|canReview|contractor/);
  });
});
