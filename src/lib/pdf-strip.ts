// Layout math for the horizontal PERT-CPM PDF viewer (no framework imports, so it is unit-tested).
// All pages sit side by side in one strip, in page order, with no gaps. Page sizes are CSS pixels at
// 100% (actual size); a zoom multiplies them.

export type PageSize = { width: number; height: number };
export type StripPage = { left: number; width: number; height: number };
export type Strip = { pages: StripPage[]; width: number; height: number };

/** PDF sizes are in points (1/72 inch); CSS pixels are 1/96 inch. */
export const CSS_PX_PER_PDF_POINT = 96 / 72;
export const MIN_ZOOM = 0.05;
export const MAX_ZOOM = 5;
export const ZOOM_STEP = 1.25;
/** The largest canvas (in device pixels) drawn for one page; browsers refuse bigger ones. */
export const MAX_CANVAS_PIXELS = 16_777_216;

export function clampZoom(zoom: number): number {
  if (!Number.isFinite(zoom) || zoom <= 0) return 1;
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));
}

/** Each page's height fills the viewer (the tallest page, if they differ), so it never scrolls vertically. */
export function fitHeightZoom(sizes: PageSize[], viewHeight: number): number {
  const tallest = Math.max(0, ...sizes.map((size) => size.height));
  if (tallest <= 0 || viewHeight <= 0) return 1;
  return clampZoom(viewHeight / tallest);
}

/** The whole document fits the viewer's width (and never overflows its height). */
export function fitWidthZoom(sizes: PageSize[], viewWidth: number, viewHeight: number): number {
  const total = sizes.reduce((sum, size) => sum + size.width, 0);
  if (total <= 0 || viewWidth <= 0) return 1;
  return clampZoom(Math.min(viewWidth / total, fitHeightZoom(sizes, viewHeight)));
}

/** Where every page sits in the strip at a zoom; sizes are rounded down so a fit never overflows. */
export function stripLayout(sizes: PageSize[], zoom: number): Strip {
  let left = 0;
  let height = 0;
  const pages = sizes.map((size) => {
    const page = { left, width: Math.floor(size.width * zoom), height: Math.floor(size.height * zoom) };
    left += page.width;
    height = Math.max(height, page.height);
    return page;
  });
  return { pages, width: left, height };
}

function maxScroll(strip: Strip, viewWidth: number): number {
  return Math.max(0, strip.width - viewWidth);
}

/** The page being looked at (0-based): the one under the middle of the viewer, or the last at the end. */
export function pageAtScroll(strip: Strip, scrollLeft: number, viewWidth: number): number {
  const last = strip.pages.length - 1;
  if (last <= 0) return 0;
  const end = maxScroll(strip, viewWidth);
  if (end <= 1) return 0;
  if (scrollLeft >= end - 1) return last;
  const middle = scrollLeft + viewWidth / 2;
  const index = strip.pages.findIndex((page) => middle < page.left + page.width);
  return index === -1 ? last : index;
}

/** "Page 2 of 5", or "All 5 pages" when the whole document is in view. */
export function pageLabel(strip: Strip, scrollLeft: number, viewWidth: number): string {
  const count = strip.pages.length;
  if (count === 0) return "";
  if (count > 1 && maxScroll(strip, viewWidth) <= 1) return `All ${count} pages`;
  return `Page ${pageAtScroll(strip, scrollLeft, viewWidth) + 1} of ${count}`;
}

/** The scroll position that brings a page's left edge into view. */
export function scrollForPage(strip: Strip, index: number, viewWidth: number): number {
  const page = strip.pages[Math.min(Math.max(index, 0), strip.pages.length - 1)];
  return page ? Math.min(page.left, maxScroll(strip, viewWidth)) : 0;
}

/** Keeps the point under the cursor (or the viewer's middle) in place when the zoom changes. */
export function zoomAnchorScroll(scroll: number, anchor: number, oldZoom: number, newZoom: number): number {
  return Math.max(0, (scroll + anchor) * (newZoom / oldZoom) - anchor);
}

/** Pages within the viewer or `margin` pixels either side of it: only these are drawn. */
export function pagesInView(strip: Strip, scrollLeft: number, viewWidth: number, margin: number): number[] {
  const from = scrollLeft - margin;
  const to = scrollLeft + viewWidth + margin;
  return strip.pages.flatMap((page, index) => (page.left + page.width > from && page.left < to ? [index] : []));
}

/** Device pixels per CSS pixel for a page's canvas: sharp on high-DPI screens, capped for huge zooms. */
export function canvasPixelRatio(cssWidth: number, cssHeight: number, devicePixelRatio: number): number {
  const ratio = devicePixelRatio > 0 ? devicePixelRatio : 1;
  const area = cssWidth * cssHeight;
  if (area <= 0 || area * ratio * ratio <= MAX_CANVAS_PIXELS) return ratio;
  return Math.sqrt(MAX_CANVAS_PIXELS / area);
}

/** The zoom shown to the user, as a percentage of actual size. */
export function zoomPercent(zoom: number): string {
  return `${Math.round(zoom * 100)}%`;
}
