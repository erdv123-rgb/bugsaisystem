"use client";

import { useEffect, useState } from "react";
import DownloadButtons from "./DownloadButtons";
import { buildPdf, loadLetterhead, PDF_TYPE } from "@/lib/doc-export";
import type { DocModel } from "@/lib/doc-export";

type Props = { model: DocModel; docxName: string; pdfName: string; /** Shown below the PDF (e.g. the letter as text, for phones that cannot show a PDF in the page). */ fallback?: React.ReactNode };

// A memorandum as its document: the same PDF as the download (the office letterhead at the top of
// every page, "Page X of Y" at the bottom), shown in the page, with Download PDF / DOCX.
export default function LetterPdfView({ model, docxName, pdfName, fallback }: Props) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let made: string | null = null;
    void (async () => {
      try {
        const letterhead = model.letterheadText ? await loadLetterhead() : undefined;
        if (cancelled) return;
        const bytes = buildPdf(letterhead ? { ...model, letterhead } : model);
        made = URL.createObjectURL(new Blob([bytes as BlobPart], { type: PDF_TYPE }));
        setUrl(made);
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
      if (made) URL.revokeObjectURL(made);
    };
  }, [model]);

  return (
    <div className="letter-pdf">
      <div className="letter-pdf-actions">
        <DownloadButtons document={model} docxName={docxName} pdfName={pdfName} />
      </div>
      {failed ? (
        <p className="pd-location-error" role="alert">The letter could not be shown as a document. Download it, or read it as text below.</p>
      ) : url ? (
        <iframe className="letter-pdf-frame" src={`${url}#view=FitH`} title={`${model.title} (PDF)`} />
      ) : (
        <p className="pd-card-empty" role="status">Preparing the letter…</p>
      )}
      {fallback && (
        <details className="letter-pdf-text">
          <summary>Read it as text</summary>
          {fallback}
        </details>
      )}
    </div>
  );
}
