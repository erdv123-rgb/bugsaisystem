// Rules of the contractor's "Upload PERT-CPM" form, which starts a new project (no framework
// imports, so they are unit-tested). The backend checks the same rules again.
import type { NewProjectPayload } from "./project-assignment";

type Validated = { ok: true; payload: NewProjectPayload } | { ok: false; message: string };

/** The file types the existing document upload accepts (ALLOWED_FILE_TYPES). */
export const PERT_CPM_ACCEPT = ".pdf,.docx,.doc,.txt,.pptx,.xlsx,.csv,.jpg,.jpeg,.png";

/** This app's server route for a PERT-CPM submission (creates the project). */
export const PERT_CPM_SUBMIT_URL = "/api/projects/pert-cpm";

/**
 * The project details (already checked with validateNewProject, the same rules as project
 * creation) and the file to send, or the first thing still missing.
 */
export function checkPertCpmSubmission(details: Validated, file: { name: string } | null): Validated {
  if (!details.ok) return details;
  if (!file) return { ok: false, message: "Choose the PERT-CPM file." };
  return details;
}

/** The multipart body: the typed project details plus the original file (never read here). */
export function buildPertCpmSubmission(payload: NewProjectPayload, file: Blob, filename: string): FormData {
  const body = new FormData();
  for (const [key, value] of Object.entries(payload)) {
    if (value !== null && value !== "") body.append(key, String(value));
  }
  body.append("file", file, filename);
  return body;
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
