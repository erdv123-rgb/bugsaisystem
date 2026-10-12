import { formatFileSize } from "@/lib/pert-cpm-upload";
import { formatProjectDate } from "@/lib/project-home";
import { pertCpmFileUrl, pertCpmPreviewKind } from "@/lib/project-detail";
import type { PertCpmBaseline } from "@/lib/project-detail";

// The project's PERT-CPM baseline exactly as the contractor uploaded it: PDFs and images
// are shown in the page, other file types are offered as a download. Nothing is redrawn.
export default function PertCpmViewer({ projectId, baseline }: { projectId: string; baseline: PertCpmBaseline | null }) {
  if (!baseline) {
    return (
      <div className="pd-empty" role="status">
        <p><strong>No PERT-CPM baseline yet.</strong></p>
        <p>The contractor assigned to this project uploads the PERT-CPM from their homepage. It will appear here unchanged.</p>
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
        <span>{baseline.filename} · {formatFileSize(baseline.size_bytes)} · uploaded by {baseline.uploaded_by} on {formatProjectDate(baseline.upload_date.slice(0, 10))}</span>
        <a href={url} target="_blank" rel="noopener">{kind === "download" ? "Download original file" : "Open original file"}</a>
      </figcaption>
    </figure>
  );
}
