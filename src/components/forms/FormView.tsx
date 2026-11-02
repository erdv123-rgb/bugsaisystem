"use client";

import { createContext, useContext } from "react";
import type { CSSProperties, ReactNode } from "react";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import type { Extracted } from "@/lib/forms/extracted";

// Shared view settings for the official form previews and the primitives that place
// values on an official page. Positions are in PDF points of the official form, so a
// value lands exactly where the printed form has its cell.

export type ViewSettings = {
  showData: boolean;
  showReview: boolean;
  names: Record<string, string>;
};

const ViewContext = createContext<ViewSettings>({ showData: true, showReview: true, names: {} });
export const ViewProvider = ViewContext.Provider;
export const useView = () => useContext(ViewContext);

type PageSize = { width: number; height: number };
const PageContext = createContext<PageSize>({ width: 612, height: 936 });

export function needsReview(field: Extracted | string | undefined): boolean {
  return typeof field === "object" && field.confidence < REVIEW_THRESHOLD;
}

/** Printed paper size of each official page size (see @page rules in forms.css). */
function paperName(width: number): string {
  if (width === 612) return "folio"; // 8.5 x 13 in
  if (width === 936) return "folio-landscape"; // 13 x 8.5 in
  if (width === 1008) return "legal-landscape"; // 14 x 8.5 in
  return "a3-landscape";
}

/** One page at the official paper size (points), optionally on the official page image. */
export function TemplatePage({ width, height, src, children, label }: { width: number; height: number; src?: string; children?: ReactNode; label: string }) {
  return (
    <PageContext.Provider value={{ width, height }}>
      <section className="tpl-page" aria-label={label} style={{ aspectRatio: `${width} / ${height}`, page: paperName(width), "--page-w": width } as CSSProperties}>
        {/* eslint-disable-next-line @next/next/no-img-element -- the official page image is the form itself */}
        {src && <img className="tpl-bg" src={src} alt="" draggable={false} />}
        {children}
      </section>
    </PageContext.Provider>
  );
}

type Box = [number, number, number, number]; // x0, y0, x1, y1 in points

/** Position children inside a rectangle of the page (points). */
export function Placed({ box, className, style, children }: { box: Box; className?: string; style?: CSSProperties; children?: ReactNode }) {
  const page = useContext(PageContext);
  const [x0, y0, x1, y1] = box;
  return (
    <div
      className={className ? `tpl-placed ${className}` : "tpl-placed"}
      style={{ left: `${(x0 / page.width) * 100}%`, top: `${(y0 / page.height) * 100}%`, width: `${((x1 - x0) / page.width) * 100}%`, height: `${((y1 - y0) / page.height) * 100}%`, ...style }}
    >
      {children}
    </div>
  );
}

type ValueProps = {
  box: Box;
  field?: Extracted | string;
  /** Font size in points, as on the printed form. */
  size?: number;
  align?: "left" | "center" | "right";
  bold?: boolean;
  /** Allow several lines (narrative cells such as Issues/Risk). */
  wrap?: boolean;
  /** The narrow font of the SWA table instead of the form's Nunito. */
  narrow?: boolean;
  /** Values filled from the project or calculated are never flagged. */
  title?: string;
};

/** A value written into a cell of the official form. Nothing is shown in blank mode. */
export function Value({ box, field, size = 9, align = "left", bold = false, wrap = false, narrow = false, title }: ValueProps) {
  const view = useView();
  if (!view.showData || field === undefined) return null;
  const text = typeof field === "string" ? field : field.value;
  if (!text) return null;
  const review = view.showReview && needsReview(field);
  const tooltip = review && typeof field === "object" ? `Needs review: read with ${Math.round(field.confidence * 100)}% confidence` : title;
  return (
    <Placed box={box} className={`tpl-value tpl-value--${align}${wrap ? " tpl-value--wrap" : ""}${narrow ? " tpl-value--narrow" : ""}${review ? " tpl-review" : ""}`} style={{ "--fs": size, fontWeight: bold ? 700 : 400 } as CSSProperties}>
      <span title={tooltip}>{text}</span>
    </Placed>
  );
}

/** A tick or other mark placed in a printed box or bullet. */
export function Mark({ box, field, symbol = "✓", size = 9 }: { box: Box; field?: Extracted | boolean; symbol?: string; size?: number }) {
  const view = useView();
  if (!view.showData || !field) return null;
  const review = view.showReview && typeof field === "object" && needsReview(field);
  return (
    <Placed box={box} className={`tpl-value tpl-value--center tpl-mark${review ? " tpl-review" : ""}`} style={{ "--fs": size } as CSSProperties}>
      <span>{symbol}</span>
    </Placed>
  );
}

/** Fills a printed check box, the way the official filled-in SWA marks the project status. */
export function FillBox({ box, on }: { box: Box; on: boolean }) {
  const view = useView();
  if (!view.showData || !on) return null;
  return <Placed box={box} className="tpl-fill" />;
}

/**
 * The signatory's name, written over the printed "NAME & SIGNATURE" placeholder (as on
 * the official filled-in SWA). The position title below it is part of the form and
 * never changes.
 */
export function SignatoryName({ box, role, size = 10 }: { box: Box; role: string; size?: number }) {
  const { names } = useView();
  const name = names[role]?.trim();
  if (!name) return null;
  return (
    <Placed box={box} className="tpl-value tpl-signatory" style={{ "--fs": size } as CSSProperties}>
      <span>{name}</span>
    </Placed>
  );
}

/** Covers a printed page number with the correct one (pages vary with the SWA length). */
export function PageNumber({ box, text, size = 10, italic = true, cover = false }: { box: Box; text: string; size?: number; italic?: boolean; cover?: boolean }) {
  return (
    <Placed box={box} className={`tpl-value tpl-value--right tpl-page-number${cover ? " tpl-cover" : ""}`} style={{ "--fs": size, fontStyle: italic ? "italic" : "normal" } as CSSProperties}>
      <span>{text}</span>
    </Placed>
  );
}
