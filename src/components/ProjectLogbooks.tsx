"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { buildLogbookUpload, checkLogbookUpload, LOGBOOK_ACCEPT, LOGBOOK_STATUS_LABELS, logbookFileUrl, logbookPagePath, logbooksUrl } from "@/lib/daily-logbooks";
import type { LogbookDetail, LogbookSummary } from "@/lib/daily-logbooks";
import { formatFileSize } from "@/lib/pert-cpm-upload";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-logbooks.css";
import { manilaDate } from "@/lib/local-date";

type Props = {
  projectId: string;
  logbooks: LogbookSummary[];
  /** Site engineers are offered the upload (the backend also requires project membership). */
  canUpload: boolean;
  /** Today's date (YYYY-MM-DD) on the server, so the date check does not depend on the browser clock. */
  today: string;
  error?: string;
};

// Daily Construction Logbook Sheets of the project, one per date. The site engineer uploads the
// scanned handwritten sheet; OCR and the AI extraction fill in the form's fields, which stay
// "needs review" until the site engineer checks them against the scan and verifies the logbook.
export default function ProjectLogbooks({ projectId, logbooks, canUpload, today, error }: Props) {
  const router = useRouter();
  const [logDate, setLogDate] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const existing = logbooks.find((logbook) => logbook.log_date === logDate);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const issue = checkLogbookUpload(logDate, file, today);
    if (issue || !file) return setProblem(issue ?? "Choose the scanned logbook sheet.");
    if (existing?.status === "verified") return setProblem(`The logbook for ${formatProjectDate(logDate)} is already verified and cannot be replaced.`);
    if (existing && !replace) return setProblem(`A logbook for ${formatProjectDate(logDate)} is waiting for review. Open it, or tick "Replace the unverified draft" to upload a new scan instead.`);
    setBusy(true);
    setProblem("");
    const response = await requestJson<LogbookDetail>(
      logbooksUrl(projectId),
      { method: "POST", body: buildLogbookUpload(logDate, file, file.name, Boolean(existing) && replace) },
      "The logbook could not be uploaded.",
    );
    if (!response.ok) {
      setBusy(false);
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    router.push(logbookPagePath(projectId, response.data.id));
  }

  return (
    <section className="pd-card" aria-label="Daily logbooks">
      <h2>Daily logbooks</h2>
      <p className="pd-card-sub">
        Daily Construction Logbook Sheets (SD-ECO-ECO-008) uploaded by the site engineer. Values are read from the scan with OCR and a reading service, and are monitoring data only after the site engineer checks them and verifies the logbook.
      </p>

      {canUpload && (
        <form className="lb-upload" onSubmit={upload}>
          <label>Date of the logbook sheet *<input type="date" value={logDate} max={today} onChange={(event) => setLogDate(event.target.value)} disabled={busy} required /></label>
          <label>Scanned logbook sheet (PDF, JPG or PNG) *<input type="file" accept={LOGBOOK_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} disabled={busy} required /></label>
          {existing?.status === "needs_review" && (
            <label className="lb-check"><input type="checkbox" checked={replace} onChange={(event) => setReplace(event.target.checked)} disabled={busy} /> Replace the unverified draft for this date</label>
          )}
          <div>
            <button type="submit" className="pd-small-button" disabled={busy}>{busy ? "Reading the scan…" : "Upload and read the scan"}</button>
          </div>
          {busy && <p className="pd-card-note" role="status">Reading the scan with the service can take a minute or two. Nothing is saved unless it succeeds.</p>}
        </form>
      )}
      {problem && <p className="pd-location-error" role="alert">{problem}</p>}
      {error && <p className="pd-card-empty">{error}</p>}

      {logbooks.length === 0 ? (
        !error && <p className="pd-card-empty">No daily logbooks have been uploaded for this project.</p>
      ) : (
        <ul className="lb-list">
          {logbooks.map((logbook) => (
            <li key={logbook.id} className={`lb-item lb-${logbook.status} card-lift`}>
              <p className="lb-item-head">
                <Link className="card-lift-accent" href={logbookPagePath(projectId, logbook.id)}>{formatProjectDate(logbook.log_date)}</Link>
                <strong>{LOGBOOK_STATUS_LABELS[logbook.status]}</strong>
              </p>
              <p className="lb-meta">
                CL No. {logbook.cl_no ?? "—"} · uploaded by {logbook.uploaded_by}
                {logbook.status === "verified"
                  ? ` · verified by ${logbook.verified_by}${logbook.verified_at ? ` on ${formatProjectDate(manilaDate(logbook.verified_at))}` : ""}`
                  : ` · ${logbook.values_to_review} ${logbook.values_to_review === 1 ? "value needs" : "values need"} review`}
              </p>
              <p className="lb-meta">
                Scan: <a href={logbookFileUrl(projectId, logbook.id)} target="_blank" rel="noopener">{logbook.file.filename}</a> ({formatFileSize(logbook.file.size_bytes)})
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
