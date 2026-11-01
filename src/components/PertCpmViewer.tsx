import { Suspense, type ReactNode } from "react";
import PertCpmExcel from "@/components/PertCpmExcel";
import PertCpmPdfViewer from "@/components/PertCpmPdfViewer";
import { formatFileSize } from "@/lib/pert-cpm-upload";
import { formatProjectDate } from "@/lib/project-home";
import { isExcelFile, pertCpmFileUrl, pertCpmPreviewKind } from "@/lib/project-detail";
import type { PertCpmBaseline } from "@/lib/project-detail";
import { manilaDate } from "@/lib/local-date";

// The project's PERT-CPM baseline exactly as it was uploaded: PDFs are shown with their pages side
// by side (the schedule runs left to right across them), images as they are, Excel workbooks as
// Excel shows them (cells, shapes and pictures, with sheet tabs and zoom), other file types are
// offered as a download. Nothing is redrawn or read out of the file. Without a baseline, a
// manager is offered the upload (children); everyone else sees that it is still missing.
export default function PertCpmViewer({ projectId, baseline, children }: { projectId: string; baseline: PertCpmBaseline | null; children?: ReactNode }) {
  if (!baseline) {
    return (
      <div className="pd-empty" role="status">
        <p><strong>No PERT-CPM baseline yet.</strong></p>
        {children ?? <p>The manager uploads the contractor&apos;s PERT-CPM after verifying it. It will appear here unchanged.</p>}
      </div>
    );
  }

  const url = pertCpmFileUrl(projectId);
  const kind = pertCpmPreviewKind(baseline.content_type);
  const excel = isExcelFile(baseline.content_type, baseline.filename);
  return (
    <figure className="pd-pert">
      {kind === "pdf" && <PertCpmPdfViewer key={url} url={url} filename={baseline.filename} />}
      {/* eslint-disable-next-line @next/next/no-img-element -- the original uploaded image, shown as-is */}
      {kind === "image" && <img className="pd-pert-image" src={url} alt={`PERT-CPM: ${baseline.filename}`} />}
      {excel && (
        <Suspense fallback={<p className="xlsx-error" role="status">Opening the Excel file…</p>}>
          <PertCpmExcel projectId={projectId} />
        </Suspense>
      )}
      {kind === "download" && !excel && (
        <div className="pd-empty">
          <p><strong>This file type cannot be shown in the browser.</strong></p>
          <p>Download the original file to view it.</p>
        </div>
      )}
      <figcaption>
        <span>{baseline.filename} · {formatFileSize(baseline.size_bytes)} · uploaded by {baseline.uploaded_by} on {formatProjectDate(manilaDate(baseline.upload_date))}</span>
        {/* The PDF viewer has its own "Download original file" link. */}
        {kind !== "pdf" && <a href={url} target="_blank" rel="noopener">{kind === "download" ? "Download original file" : "Open original file"}</a>}
      </figcaption>
    </figure>
  );
}
