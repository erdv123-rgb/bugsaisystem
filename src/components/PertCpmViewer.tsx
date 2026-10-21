import type { ReactNode } from "react";
import { formatFileSize } from "@/lib/pert-cpm-upload";
import { formatProjectDate } from "@/lib/project-home";
import { pertCpmFileUrl, pertCpmPreviewKind } from "@/lib/project-detail";
import type { PertCpmBaseline } from "@/lib/project-detail";
import { manilaDate } from "@/lib/local-date";

// The project's PERT-CPM baseline exactly as it was uploaded: PDFs and images are shown in the
// page, other file types are offered as a download. Nothing is redrawn. Without a baseline, a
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
  return (
    <figure className="pd-pert">
      {kind === "pdf" && <iframe className="pd-pert-frame" src={url} title={`PERT-CPM: ${baseline.filename}`} />}
      {/* eslint-disable-next-line @next/next/no-img-element -- the original uploaded image, shown as-is */}
      {kind === "image" && <img className="pd-pert-image" src={url} alt={`PERT-CPM: ${baseline.filename}`} />}
      {kind === "download" && (
        <div className="pd-empty">
          <p><strong>This file type cannot be shown in the browser.</strong></p>
          <p>Download the original file to view it.</p>
        </div>
      )}
      <figcaption>
        <span>{baseline.filename} · {formatFileSize(baseline.size_bytes)} · uploaded by {baseline.uploaded_by} on {formatProjectDate(manilaDate(baseline.upload_date))}</span>
        <a href={url} target="_blank" rel="noopener">{kind === "download" ? "Download original file" : "Open original file"}</a>
      </figcaption>
    </figure>
  );
}
