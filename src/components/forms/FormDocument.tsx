"use client";

import { useState } from "react";
import type { ReactNode } from "react";
import type { SignatoryRole } from "@/lib/forms/definitions";
import { nunito } from "@/lib/forms/fonts";
import { ViewProvider } from "./FormView";
import PrintButton from "./PrintButton";

export type ReviewItem = { label: string; confidence: number };

type Props = {
  signatories: SignatoryRole[];
  /** True when extracted (OCR) and project values are placed on the form; false = blank form. */
  hasData: boolean;
  /** False for values the system generated from verified data (no review controls). */
  reviewable?: boolean;
  reviewItems: ReviewItem[];
  children: ReactNode;
};

// Wraps the official pages of one form. Everything here sits outside the document: the
// review controls (only when extracted values are shown), the signatory names (the only
// information a person types in; the positions themselves are fixed by the form) and printing.
export default function FormDocument({ signatories, hasData, reviewable = true, reviewItems, children }: Props) {
  const [showReview, setShowReview] = useState(true);
  const [names, setNames] = useState<Record<string, string>>({});
  const [editingNames, setEditingNames] = useState(false);

  return (
    <ViewProvider value={{ showData: hasData, showReview, names }}>
      <div className="doc-controls no-print">
        {hasData && reviewable && (
          <label className="doc-toggle">
            <input type="checkbox" checked={showReview} onChange={(event) => setShowReview(event.target.checked)} />
            Highlight values that need review
          </label>
        )}
        <button type="button" className="doc-names-button" onClick={() => setEditingNames((open) => !open)} aria-expanded={editingNames}>
          {editingNames ? "Close signatory names" : "Signatory names"}
        </button>
        <PrintButton />
      </div>

      {editingNames && (
        <section className="panel doc-names no-print" aria-label="Signatory names">
          <h2>Signatory names</h2>
          <p>Positions are fixed by the official form. Only the person&apos;s name can be supplied; it is printed over &ldquo;NAME &amp; SIGNATURE&rdquo;. Not saved in this preview.</p>
          <div className="doc-names-grid">
            {signatories.map((role) => (
              <label key={role.key}>
                <span>{role.position}</span>
                <input value={names[role.key] ?? ""} maxLength={80} autoComplete="off" placeholder="Name" onChange={(event) => setNames((current) => ({ ...current, [role.key]: event.target.value }))} />
              </label>
            ))}
          </div>
        </section>
      )}

      {hasData && reviewItems.length > 0 && (
        <section className="doc-review no-print" aria-label="Values that need review">
          <p><b>{reviewItems.length} {reviewItems.length === 1 ? "value needs" : "values need"} review</b> (read with low confidence, so they are not trusted until someone checks them against the scanned form):</p>
          <ul>
            {reviewItems.map((item) => <li key={item.label}>{item.label} <span>({Math.round(item.confidence * 100)}% confidence)</span></li>)}
          </ul>
        </section>
      )}

      <div className={`doc-pages ${nunito.className}`}>{children}</div>
    </ViewProvider>
  );
}
