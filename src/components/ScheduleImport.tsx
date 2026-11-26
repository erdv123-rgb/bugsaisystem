"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import { floatLabel, formatAmount, WORK_SETTING_LABELS } from "@/lib/project-activities";
import { formatProjectDate } from "@/lib/project-home";
import {
  BASIS_LABELS,
  flaggedCount,
  IMPORT_ACCEPT,
  importBody,
  isImportable,
  parseScheduleImport,
  replaceQuestion,
  saveBody,
  scheduleImportUrl,
  scheduleSaveUrl,
} from "@/lib/schedule-import";
import type { ScheduleImport as Preview } from "@/lib/schedule-import";
import "@/styles/dashboards/project-activities.css";

type Props = {
  projectId: string;
  /** The uploaded PERT-CPM baseline's file name (only .xlsx and .csv can be imported). */
  baselineFilename: string;
  originalFileUrl: string;
  /** Activities saved now (a save replaces them after a confirm). */
  savedCount: number;
};

// Schedule setup: the schedule is imported from the item table of the contractor's PERT-CPM
// Excel/CSV file (the stored baseline, or a chosen file) and shown read-only exactly as it will be
// saved, with the warnings to check. Nothing can be typed or edited: a problem is fixed in the
// file, which is imported again. Nothing is saved until Save schedule, which replaces the whole
// schedule. The uploaded file is never changed.
export default function ScheduleImport({ projectId, baselineFilename, originalFileUrl, savedCount }: Props) {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  const baselineImportable = isImportable(baselineFilename);

  async function importFile(chosen: File | null) {
    setProblem("");
    if (chosen && !isImportable(chosen.name)) return setProblem("Choose an Excel (.xlsx) or CSV file.");
    setBusy("import");
    setPreview(null);
    const response = await requestJson<unknown>(scheduleImportUrl(projectId), { method: "POST", body: importBody(chosen) }, "The file could not be imported.");
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    const parsed = parseScheduleImport(response.data);
    if (!parsed) return setProblem("The imported schedule could not be read. Reload the page and try again.");
    setPreview(parsed);
  }

  async function save() {
    if (!preview) return;
    const question = replaceQuestion(savedCount, preview.activities.length);
    if (question && !(await confirmDialog(question, { title: "Replace the saved schedule?", okLabel: "Replace" }))) return;
    setBusy("save");
    setProblem("");
    const response = await requestJson<unknown>(scheduleSaveUrl(projectId), { method: "PUT", body: saveBody(preview, file) }, "The schedule could not be saved.");
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    router.push(`/dashboard/projects/${projectId}`);
    router.refresh();
  }

  const flagged = preview ? flaggedCount(preview) : 0;
  return (
    <div className="pa-editor">
      <p className="pa-source">
        The schedule is imported from the item table of the contractor&apos;s PERT-CPM Excel or CSV file. Once saved, you can edit its activities below under Edit schedule, or correct the file and import it again.
        The uploaded file stays unchanged. <a href={originalFileUrl} target="_blank" rel="noopener">Open the original PERT-CPM file</a>.
      </p>
      <p className="pd-card-note">
        Planned dates come from the file: from a Predecessor (Depends on) column with the No. of Days (CPM), else from Start and Finish columns, else, in Excel, from the bar chart
        (the filled cells under period headers such as “March 28 - April 30, 2025”). A CSV file has no colours, so it needs a Predecessor column or Start and Finish columns.
      </p>

      <section className="pa-import" aria-label="Import from the PERT-CPM file">
        <h3>Import from PERT-CPM file</h3>
        {baselineImportable ? (
          <p className="pd-card-note">Reads the schedule from {baselineFilename}, or from another .xlsx or .csv file you choose.</p>
        ) : (
          <p className="pd-card-note">
            The PERT-CPM file ({baselineFilename}) is a PDF or an image, so the schedule cannot be read from it. Import the schedule from the Excel (.xlsx) or CSV version of the same PERT-CPM.
          </p>
        )}
        <div className="pa-import-actions">
          {baselineImportable && (
            <button type="button" className="pd-small-button" onClick={() => { setFile(null); void importFile(null); }} disabled={busy !== ""}>
              {busy === "import" && !file ? "Importing…" : "Import from PERT-CPM file"}
            </button>
          )}
          <label>
            <span>{baselineImportable ? "Or choose an .xlsx or .csv file" : "Choose the .xlsx or .csv file"}</span>
            <input type="file" accept={IMPORT_ACCEPT} onChange={(event) => { setFile(event.target.files?.[0] ?? null); setPreview(null); }} disabled={busy !== ""} />
          </label>
          <button type="button" className="button-quiet" onClick={() => importFile(file)} disabled={busy !== "" || !file}>
            {busy === "import" && file ? "Importing…" : "Import chosen file"}
          </button>
        </div>
        {problem && <p className="pd-location-error" role="alert">{problem}</p>}
      </section>

      {preview && (
        <section className="pa-preview" aria-label="Imported schedule (preview)">
          <div className="pa-imported" role="status">
            <p>
              <strong>{preview.activities.length} activities from {preview.filename}</strong>
              {preview.sheet ? ` (sheet “${preview.sheet}”, header on row ${preview.header_row})` : ` (header on row ${preview.header_row})`}. Nothing is saved yet.
            </p>
            <p>{BASIS_LABELS[preview.basis]}</p>
            <p>
              Schedule {formatProjectDate(preview.planned_start)} – {formatProjectDate(preview.planned_finish)} · Critical path:{" "}
              {preview.critical_path === null ? "not available" : preview.critical_path.join(" → ") || "—"}
            </p>
            {preview.days_beyond_end > 0 && (
              <p className="pa-warning">The schedule finishes {preview.days_beyond_end} days after the project end date ({formatProjectDate(preview.project_end_date)}).</p>
            )}
            {preview.renamed_codes.length > 0 && (
              <div>
                <p>Repeated codes were made unique:</p>
                <ul>{preview.renamed_codes.map((item) => <li key={item}>{item}</li>)}</ul>
              </div>
            )}
            {preview.ambiguous_predecessors.length > 0 && (
              <div>
                <p>Predecessors naming a repeated item were linked to its first occurrence:</p>
                <ul>{preview.ambiguous_predecessors.map((item) => <li key={item}>{item}</li>)}</ul>
              </div>
            )}
            {preview.skipped.length > 0 && <p>Skipped: {preview.skipped.map((item) => `row ${item.row_number} (${item.reason})`).join(", ")}.</p>}
            {preview.warnings.map((message) => <p key={message} className="pa-warning">{message}</p>)}
            {flagged > 0 && <p className="pa-warning">{flagged} {flagged === 1 ? "row has" : "rows have"} something to check (see the Check column). To change them, correct the file and import it again.</p>}
          </div>

          <div className="pa-table-wrap">
            <table className="pa-table">
              <thead>
                <tr>
                  <th scope="col">Row</th>
                  <th scope="col">Code</th>
                  <th scope="col">Activity</th>
                  <th scope="col">Days</th>
                  <th scope="col">Depends on</th>
                  <th scope="col">Planned start</th>
                  <th scope="col">Planned finish</th>
                  <th scope="col">Float</th>
                  <th scope="col">Setting</th>
                  <th scope="col">Amount</th>
                  <th scope="col">wt%</th>
                  <th scope="col">Check</th>
                </tr>
              </thead>
              <tbody>
                {preview.activities.map((activity) => (
                  <tr key={activity.code} className={activity.is_critical ? "pa-critical" : undefined}>
                    <td>{activity.row_number}</td>
                    <th scope="row">{activity.code}</th>
                    <td>
                      {activity.description}
                      {(activity.item_no || activity.work_group) && <span className="pa-muted">{[activity.item_no && `Item ${activity.item_no}`, activity.work_group].filter(Boolean).join(" · ")}</span>}
                    </td>
                    <td>{activity.duration_days}</td>
                    <td>{activity.predecessors.join(", ") || "—"}</td>
                    <td>{formatProjectDate(activity.planned_start)}</td>
                    <td>{formatProjectDate(activity.planned_finish)}</td>
                    <td>{floatLabel(activity)}</td>
                    <td>{activity.work_setting ? WORK_SETTING_LABELS[activity.work_setting] : "—"}</td>
                    <td>{activity.amount !== null ? formatAmount(activity.amount) : "—"}</td>
                    <td>{activity.weight_percent !== null ? `${Number(activity.weight_percent.toFixed(2))}%` : "—"}</td>
                    <td className="pa-check">{activity.warnings.length ? <ul>{activity.warnings.map((message) => <li key={message}>{message}</li>)}</ul> : "OK"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="pd-location-actions">
            <button type="button" className="pd-small-button" onClick={save} disabled={busy !== ""}>{busy === "save" ? "Saving…" : "Save schedule"}</button>
          </div>
          <p className="pd-card-note">
            {savedCount > 0 ? `Saving replaces the whole schedule (${savedCount} saved ${savedCount === 1 ? "activity" : "activities"}). ` : ""}
            The file is read again when you save; the original PERT-CPM file is not changed.
          </p>
        </section>
      )}
    </div>
  );
}
