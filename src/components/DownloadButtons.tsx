"use client";

import { downloadDocx, downloadPdf } from "@/lib/doc-export";
import type { DocModel } from "@/lib/doc-export";

type Props = { document: DocModel | (() => DocModel); docxName: string; pdfName: string };

/** "Download DOCX" and "Download PDF" of a document (built when clicked), e.g. a memorandum letter. */
export default function DownloadButtons({ document, docxName, pdfName }: Props) {
  const model = () => (typeof document === "function" ? document() : document);
  return (
    <span className="pd-exec-downloads">
      <button type="button" className="pd-small-button" onClick={() => downloadDocx(model(), docxName)}>Download DOCX</button>
      <button type="button" className="pd-small-button" onClick={() => downloadPdf(model(), pdfName)}>Download PDF</button>
    </span>
  );
}
