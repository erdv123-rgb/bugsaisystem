"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { REVISION_STATUS_LABELS, revisionFileUrl, revisionReviewUrl, revisionsUrl, validateReview } from "@/lib/dashboard-feeds";
import type { PertCpmRevision } from "@/lib/dashboard-feeds";
import { formatFileSize, PERT_CPM_ACCEPT } from "@/lib/pert-cpm-upload";
import { formatProjectDate } from "@/lib/project-home";
import { pertCpmPreviewKind } from "@/lib/project-detail";
import PertCpmPdfViewer from "@/components/PertCpmPdfViewer";
import "@/styles/dashboards/project-revisions.css";
import { manilaDate } from "@/lib/local-date";

type Props = {
  projectId: string;
  revisions: PertCpmRevision[];
  hasBaseline: boolean;
  /** Managers upload revisions (the backend checks again). */
  canUpload: boolean;
  /** Managers and the project's site engineers may review (the backend checks again). */
  canReview: boolean;
  error?: string;
};

// Revised PERT-CPM files, uploaded by a manager. A revision is a new file next to the original
// baseline (which is never replaced). It counts as a plan change only after a manager (also the
// uploader) or the project's site engineer reviews it and explicitly confirms the change is
// significant; nothing is compared automatically. Contractors view the list and the files.
export default function PertCpmRevisions({ projectId, revisions, hasBaseline, canUpload, canReview, error }: Props) {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const [reviews, setReviews] = useState<Record<string, { decision: string; note: string }>>({});
  const [viewing, setViewing] = useState("");

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return setProblem("Choose the revised PERT-CPM file.");
    const form = event.currentTarget;
    const body = new FormData();
    body.append("file", file, file.name);
    if (summary.trim()) body.append("change_summary", summary.trim());
    setBusy("upload");
    setProblem("");
    setMessage("");
    const response = await requestJson<PertCpmRevision>(revisionsUrl(projectId), { method: "POST", body }, "The revision could not be uploaded.");
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setProblem(response.message);
      return;
    }
    setFile(null);
    setSummary("");
    form.reset();
    setMessage(`Revision ${response.data.revision_number} uploaded. It is not a confirmed plan change until it is reviewed below.`);
    router.refresh();
  }

  async function submitReview(revision: PertCpmRevision) {
    const checked = validateReview(reviews[revision.id] ?? { decision: "", note: "" });
    if (!checked.ok) return setProblem(checked.message);
    setBusy(revision.id);
    setProblem("");
    setMessage("");
    const response = await requestJson<PertCpmRevision>(
      revisionReviewUrl(projectId, revision.id),
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(checked.payload) },
      "The review could not be saved.",
    );
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setProblem(response.message);
      return;
    }
    setMessage(checked.payload.decision === "confirmed_significant"
      ? `Revision ${revision.revision_number} confirmed as a significant plan change. The managers are alerted and the project's contractors are notified.`
      : `Revision ${revision.revision_number} recorded as not a significant change.`);
    router.refresh();
  }

  const setReview = (id: string, change: Partial<{ decision: string; note: string }>) =>
    setReviews((current) => ({ ...current, [id]: { ...(current[id] ?? { decision: "", note: "" }), ...change } }));

  return (
    <section className="pd-card" aria-label="PERT-CPM revisions">
      <h2>PERT-CPM revisions</h2>
      <p className="pd-card-sub">
        Revised PERT-CPM files, uploaded by the manager after verifying the contractor&apos;s schedule. The original baseline above is never replaced. A revision is a plan change only after a manager or the project&apos;s site engineer reviews it and confirms it; the contractor is then notified.
      </p>
      {error && <p className="pd-card-empty">{error}</p>}

      {canUpload && hasBaseline && (
        <form className="pr-upload" onSubmit={upload}>
          <label>Revised PERT-CPM file *<input type="file" accept={PERT_CPM_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} disabled={busy !== ""} required /></label>
          <label>Summary of changes (typed by you)<textarea value={summary} onChange={(event) => setSummary(event.target.value)} maxLength={2000} rows={2} disabled={busy !== ""} /></label>
          <div><button type="submit" className="pd-small-button" disabled={busy !== ""}>{busy === "upload" ? "Uploading…" : "Upload revision"}</button></div>
        </form>
      )}
      {canUpload && !hasBaseline && <p className="pd-card-empty">Upload the original PERT-CPM first; revisions come after it.</p>}

      {revisions.length === 0 ? (
        !error && <p className="pd-card-empty">No revisions have been uploaded.</p>
      ) : (
        <ul className="pr-list">
          {revisions.map((revision) => {
            const draft = reviews[revision.id] ?? { decision: "", note: "" };
            const fileUrl = revisionFileUrl(projectId, revision.id);
            const kind = pertCpmPreviewKind(revision.content_type);
            const open = viewing === revision.id;
            return (
              <li key={revision.id} className={`pr-item pr-${revision.review_status}`}>
                <p className="pr-meta">Revision {revision.revision_number} · {formatProjectDate(manilaDate(revision.submitted_at))} · by {revision.submitted_by} · <strong>{REVISION_STATUS_LABELS[revision.review_status]}</strong></p>
                <p>
                  <a href={fileUrl} target="_blank" rel="noopener">{revision.filename}</a> ({formatFileSize(revision.size_bytes)})
                  {kind !== "download" && (
                    <> · <button type="button" className="pr-view-button" onClick={() => setViewing(open ? "" : revision.id)} aria-expanded={open}>{open ? "Hide file" : "View file"}</button></>
                  )}
                </p>
                {/* One revision file is open at a time; PDFs show their pages side by side like the baseline. */}
                {open && kind === "pdf" && <div className="pr-file"><PertCpmPdfViewer key={fileUrl} url={fileUrl} filename={revision.filename} /></div>}
                {/* eslint-disable-next-line @next/next/no-img-element -- the original uploaded image, shown as-is */}
                {open && kind === "image" && <div className="pr-file"><img className="pd-pert-image" src={fileUrl} alt={`PERT-CPM revision ${revision.revision_number}: ${revision.filename}`} /></div>}
                {revision.change_summary && <p className="pr-text"><span>Summary of changes:</span> {revision.change_summary}</p>}
                {revision.review_status !== "pending_review" && (
                  <p className="pr-text"><span>Review by {revision.reviewed_by}{revision.reviewed_at ? ` on ${formatProjectDate(manilaDate(revision.reviewed_at))}` : ""}:</span> {revision.review_note}</p>
                )}
                {canReview && revision.review_status === "pending_review" && (
                  <fieldset className="pr-review" disabled={busy !== ""}>
                    <legend>Review this revision</legend>
                    <label><input type="radio" name={`decision-${revision.id}`} checked={draft.decision === "confirmed_significant"} onChange={() => setReview(revision.id, { decision: "confirmed_significant" })} /> Confirm a significant plan change</label>
                    <label><input type="radio" name={`decision-${revision.id}`} checked={draft.decision === "not_significant"} onChange={() => setReview(revision.id, { decision: "not_significant" })} /> Not a significant change</label>
                    <label>Review note *<textarea value={draft.note} onChange={(event) => setReview(revision.id, { note: event.target.value })} maxLength={2000} rows={2} /></label>
                    <div><button type="button" className="pd-small-button" onClick={() => submitReview(revision)}>{busy === revision.id ? "Saving…" : "Save review"}</button></div>
                  </fieldset>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {message && <p className="pd-card-note" role="status">{message}</p>}
      {problem && <p className="pd-location-error" role="alert">{problem}</p>}
    </section>
  );
}
