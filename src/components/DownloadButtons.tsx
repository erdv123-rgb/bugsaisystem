"use client";

import { useState } from "react";
import { downloadDocx, downloadPdf, loadLetterhead } from "@/lib/doc-export";
import type { DocModel } from "@/lib/doc-export";

type Props = { document: DocModel | (() => DocModel); docxName: string; pdfName: string };

/** "Download DOCX" and "Download PDF" of a document (built when clicked), e.g. a memorandum letter,
 *  with the office letterhead on every page when the document has one (letterheadText). */
export default function DownloadButtons({ document, docxName, pdfName }: Props) {
  const [busy, setBusy] = useState(false);
  async function download(save: (model: DocModel, name: string) => void, name: string) {
    setBusy(true);
    try {
      const model = typeof document === "function" ? document() : document;
      const letterhead = model.letterheadText ? await loadLetterhead() : undefined;
      save(letterhead ? { ...model, letterhead } : model, name);
    } finally {
      setBusy(false);
    }
  }
  return (
    <span className="pd-exec-downloads">
      <button type="button" className="pd-small-button" onClick={() => void download(downloadDocx, docxName)} disabled={busy}>Download DOCX</button>
      <button type="button" className="pd-small-button" onClick={() => void download(downloadPdf, pdfName)} disabled={busy}>Download PDF</button>
    </span>
  );
}
