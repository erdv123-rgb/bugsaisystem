// Project page helpers (no framework imports, so they are unit-tested).
import type { ProjectSummary } from "./types";

/** The project's PERT-CPM baseline: the original file a manager uploaded (GET /projects/{id}). */
export type PertCpmBaseline = {
  file_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  uploaded_by: string;
  upload_date: string;
};

export type ProjectDetail = ProjectSummary & { pert_cpm: PertCpmBaseline | null };

/** URL of the original PERT-CPM file through this app's server. */
export function pertCpmFileUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/pert-cpm`;
}

/** How the original file is shown: PDFs and images in the page, anything else as a download. */
export function pertCpmPreviewKind(contentType: string): "pdf" | "image" | "download" {
  const type = contentType.split(";")[0].trim().toLowerCase();
  if (type === "application/pdf") return "pdf";
  if (type === "image/png" || type === "image/jpeg") return "image";
  return "download";
}

/** An Excel workbook (.xlsx), shown in the page as Excel draws it; checked by type or, for a generic type, by name. */
export function isExcelFile(contentType: string, filename: string): boolean {
  const type = contentType.split(";")[0].trim().toLowerCase();
  if (type === "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet") return true;
  return (type === "" || type === "application/octet-stream" || type === "application/zip") && /\.xlsx$/i.test(filename);
}

export type Coordinates ={ latitude: number; longitude: number };

/** The project's stored coordinates, or null when it has none (they are never guessed). */
export function projectCoordinates(project: { latitude: number | null; longitude: number | null }): Coordinates | null {
  const { latitude, longitude } = project;
  if (typeof latitude !== "number" || typeof longitude !== "number") return null;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
  return { latitude, longitude };
}

/** The project on openstreetmap.org (opens in a new tab). */
export function mapLinkUrl({ latitude, longitude }: Coordinates): string {
  return `https://www.openstreetmap.org/?mlat=${latitude.toFixed(5)}&mlon=${longitude.toFixed(5)}#map=16/${latitude.toFixed(5)}/${longitude.toFixed(5)}`;
}
