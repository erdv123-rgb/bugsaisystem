"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { computeCpm } from "@/lib/forms/schedule";
import { formatProjectDate } from "@/lib/project-home";
import { activitiesUrl, buildActivityPayload, emptyRow, formatAmount, reviewSchedule, WORK_SETTING_LABELS, WORK_SETTINGS } from "@/lib/project-activities";
import type { ActivityRow } from "@/lib/project-activities";
import { filledRowCount, IMPORT_ACCEPT, importWarnings, isImportable, parseScheduleImport, rowsFromImport, scheduleImportUrl } from "@/lib/schedule-import";
import type { ImportInfo } from "@/lib/schedule-import";
import "@/styles/dashboards/project-activities.css";

type Props = {
  projectId: string;
  projectStart: string;
  projectEnd: string;
  initialRows: ActivityRow[];
  originalFileUrl: string;
  /** The uploaded PERT-CPM baseline's file name (only .xlsx and .csv can be imported). */
  baselineFilename: string;
};

type Field = Exclude<keyof ActivityRow, "key">;

// A manager enters the activities of the contractor's PERT-CPM: typed in, or imported from the
// item table of its Excel/CSV file (the baseline, or a chosen file) as a preview to review and
// edit. The uploaded file is never changed. The schedule is reviewed live with the same CPM as
// the official form; nothing is saved until Save, when the backend validates the list again,
// computes the dates it stores and replaces the saved list in one transaction.
export default function ActivityEditor({ projectId, projectStart, projectEnd, initialRows, originalFileUrl, baselineFilename }: Props) {
  const router = useRouter();
  const [rows, setRows] = useState<ActivityRow[]>(initialRows.length ? initialRows : [emptyRow("new-0")]);
  const [nextKey, setNextKey] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [imported, setImported] = useState<ImportInfo | null>(null);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState("");
  const baselineImportable = isImportable(baselineFilename);

  async function importTable(file: File | null) {
    setImportError("");
    if (file && !isImportable(file.name)) return setImportError("Choose an Excel (.xlsx) or CSV file.");
    const body = new FormData();
    if (file) body.append("file", file, file.name);
    setImporting(true);
    const response = await requestJson<unknown>(scheduleImportUrl(projectId), { method: "POST", body }, "The file could not be imported.");
    setImporting(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setImportError(response.message);
    }
    const table = parseScheduleImport(response.data);
    if (!table) return setImportError("The imported table could not be read. Reload the page and try again.");
    const filled = filledRowCount(rows);
    if (filled > 0 && !window.confirm(`Replace the ${filled} ${filled === 1 ? "activity" : "activities"} in the editor with the ${table.rows.length} imported rows? Nothing is saved until you click Save activities.`)) return;
    const result = rowsFromImport(table, `import-${nextKey}`);
    setNextKey((value) => value + 1);
    setRows(result.rows);
    setImported(result.info);
  }

  function discardImport() {
    setRows(initialRows.length ? initialRows : [emptyRow(`new-${nextKey}`)]);
    setNextKey((value) => value + 1);
    setImported(null);
  }

  const checks = imported ? importWarnings(rows, imported) : null;
  const built = buildActivityPayload(rows);
  const review = built.ok
    ? reviewSchedule(built.activities, computeCpm(built.activities.map((a) => ({ id: a.code, duration: a.duration_days, predecessors: a.predecessors }))), projectStart, projectEnd)
    : null;
  const problem = !built.ok ? built.message : review && !review.ok ? review.message : "";

  function update(key: string, field: Field, value: string) {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, [field]: value } : row)));
  }

  function addRow() {
    setRows((current) => [...current, emptyRow(`new-${nextKey}`)]);
    setNextKey((value) => value + 1);
  }

  function removeRow(key: string) {
    setRows((current) => (current.length > 1 ? current.filter((row) => row.key !== key) : [emptyRow(`new-${nextKey}`)]));
    setNextKey((value) => value + 1);
  }

  async function save() {
    if (!built.ok || !review?.ok) return;
    setBusy(true);
    setError("");
    const response = await requestJson(
      activitiesUrl(projectId),
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ activities: built.activities }) },
      "The activities could not be saved.",
    );
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setError(response.message);
      return;
    }
    router.push(`/dashboard/projects/${projectId}`);
    router.refresh();
  }

  const cell = (row: ActivityRow, field: Field, label: string, extra: Record<string, unknown> = {}) => (
    <input aria-label={`${label}, row ${rows.indexOf(row) + 1}`} value={row[field]} onChange={(event) => update(row.key, field, event.target.value)} disabled={busy} {...extra} />
  );

  return (
    <div className="pa-editor">
      <p className="pa-source">
        Enter the activities of the contractor&apos;s verified PERT-CPM: type them in, or import the item table of its Excel or CSV file and review it. The uploaded file stays unchanged.{" "}
        <a href={originalFileUrl} target="_blank" rel="noopener">Open the original PERT-CPM file</a> to compare.
      </p>

      <section className="pa-import" aria-label="Import from the PERT-CPM file">
        <h3>Import from PERT-CPM file</h3>
        {baselineImportable ? (
          <p className="pd-card-note">Reads the item table of {baselineFilename} into the editor below. You review and edit the rows; nothing is saved until you click Save activities.</p>
        ) : (
          <p className="pd-card-note">
            The PERT-CPM file ({baselineFilename}) is not an Excel or CSV file, so it cannot be imported. Choose the schedule&apos;s .xlsx or .csv file instead, or enter the activities by hand.
          </p>
        )}
        <div className="pa-import-actions">
          {baselineImportable && (
            <button type="button" className="pd-small-button" onClick={() => importTable(null)} disabled={busy || importing}>{importing ? "Importing…" : "Import from PERT-CPM file"}</button>
          )}
          <label>
            <span>{baselineImportable ? "Or choose an .xlsx or .csv file" : "Choose an .xlsx or .csv file"}</span>
            <input type="file" accept={IMPORT_ACCEPT} onChange={(event) => setImportFile(event.target.files?.[0] ?? null)} disabled={busy || importing} />
          </label>
          <button type="button" className="button-quiet" onClick={() => importTable(importFile)} disabled={busy || importing || !importFile}>Import chosen file</button>
        </div>
        {importError && <p className="pd-location-error" role="alert">{importError}</p>}
      </section>

      {imported && checks && (
        <div className="pa-imported" role="status">
          <p>
            <strong>Imported {Object.keys(imported.weights).length} rows from {imported.filename}</strong>
            {imported.sheet ? ` (sheet “${imported.sheet}”, header on row ${imported.header_row})` : ` (header on row ${imported.header_row})`}.
            {" "}Review and edit them, add dependencies{imported.has_predecessors ? " where the file has none" : " (the file has no predecessor column)"} and the work setting, then click Save activities. Nothing is saved yet.
          </p>
          {imported.skipped.length > 0 && (
            <p>Skipped: {imported.skipped.map((item) => `row ${item.row_number} (${item.reason})`).join(", ")}.</p>
          )}
          {[...imported.warnings, ...checks.summary].map((message) => <p key={message} className="pa-warning">{message}</p>)}
          <button type="button" className="button-quiet" onClick={discardImport} disabled={busy}>Discard the import</button>
        </div>
      )}
      <p className="pd-card-note">
        Dependencies are finish-to-start without lags: list the codes of the activities that must finish first, separated by commas.
        Cost is optional: enter quantity and unit cost, or a lump-sum amount. Planned dates are calculated from the project start date ({formatProjectDate(projectStart)}).
      </p>

      <div className="pa-table-wrap">
        <table className="pa-table pa-edit-table">
          <thead>
            <tr>
              <th scope="col">Code *</th>
              <th scope="col">Item no.</th>
              <th scope="col">Group</th>
              <th scope="col">Activity *</th>
              <th scope="col">Days *</th>
              <th scope="col">Depends on</th>
              <th scope="col">Setting</th>
              <th scope="col">Unit</th>
              <th scope="col">Quantity</th>
              <th scope="col">Unit cost</th>
              <th scope="col">Amount</th>
              <th scope="col">Planned</th>
              {imported && <th scope="col">wt% (file)</th>}
              {imported && <th scope="col">Check</th>}
              <th scope="col"><span className="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const dates = review?.ok ? review.dates[row.code.trim()] : undefined;
              return (
                <tr key={row.key} className={dates?.critical ? "pa-critical" : undefined}>
                  <td>{cell(row, "code", "Code", { maxLength: 20, className: "pa-narrow" })}</td>
                  <td>{cell(row, "item_no", "Item no.", { maxLength: 50, className: "pa-narrow" })}</td>
                  <td>{cell(row, "work_group", "Group", { maxLength: 255 })}</td>
                  <td>{cell(row, "description", "Activity", { maxLength: 500, className: "pa-wide" })}</td>
                  <td>{cell(row, "duration_days", "Days", { inputMode: "numeric", className: "pa-narrow" })}</td>
                  <td>{cell(row, "predecessors", "Depends on", { className: "pa-narrow", placeholder: "e.g. A, B" })}</td>
                  <td>
                    <select aria-label={`Setting, row ${rows.indexOf(row) + 1}`} value={row.work_setting} onChange={(event) => update(row.key, "work_setting", event.target.value)} disabled={busy}>
                      <option value="">Not specified</option>
                      {WORK_SETTINGS.map((setting) => <option key={setting} value={setting}>{WORK_SETTING_LABELS[setting]}</option>)}
                    </select>
                  </td>
                  <td>{cell(row, "unit", "Unit", { maxLength: 30, className: "pa-narrow" })}</td>
                  <td>{cell(row, "quantity", "Quantity", { inputMode: "decimal", className: "pa-narrow" })}</td>
                  <td>{cell(row, "unit_cost", "Unit cost", { inputMode: "decimal", className: "pa-narrow" })}</td>
                  <td>{cell(row, "amount", "Amount", { inputMode: "decimal", className: "pa-narrow", placeholder: "Lump sum" })}</td>
                  <td className="pa-planned">{dates ? `${formatProjectDate(dates.start)} – ${formatProjectDate(dates.finish)}${dates.critical ? " · critical" : ""}` : "—"}</td>
                  {imported && <td className="pa-planned">{imported.weights[row.key] != null ? `${Number(imported.weights[row.key]?.toFixed(2))}%` : "—"}</td>}
                  {imported && (
                    <td className="pa-check">
                      {checks?.byKey[row.key]?.length ? <ul>{checks.byKey[row.key].map((message) => <li key={message}>{message}</li>)}</ul> : "OK"}
                    </td>
                  )}
                  <td><button type="button" className="button-quiet" onClick={() => removeRow(row.key)} disabled={busy}>Remove</button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <button type="button" className="button-quiet pa-add" onClick={addRow} disabled={busy}>Add activity</button>

      <section className="pa-review" aria-label="Review before saving">
        <h2>Review before saving</h2>
        {problem ? (
          <p className="pa-problem" role="status">{problem}</p>
        ) : review?.ok ? (
          <>
            {review.exceedsEnd && (
              <p className="pa-warning" role="alert">
                This schedule finishes on {formatProjectDate(review.plannedFinish)}, {review.daysBeyondEnd} days after the project end date ({formatProjectDate(projectEnd)}). You can still save it; the warning is shown on the project page.
              </p>
            )}
            <dl className="pa-summary">
              <div><dt>Activities</dt><dd>{built.ok ? built.activities.length : 0}</dd></div>
              <div><dt>CPM duration</dt><dd>{review.durationDays} days</dd></div>
              <div><dt>Planned finish</dt><dd>{formatProjectDate(review.plannedFinish)}</dd></div>
              <div><dt>Critical path</dt><dd>{review.criticalPath.join(" → ") || "—"}</dd></div>
              <div><dt>Planned cost</dt><dd>{review.totalAmount !== null ? `${formatAmount(review.totalAmount)} (${review.withCost} activities)` : "Not entered"}</dd></div>
            </dl>
          </>
        ) : null}
        {error && <p className="pd-location-error" role="alert">{error}</p>}
        <div className="pd-location-actions">
          <button type="button" className="pd-small-button" onClick={save} disabled={busy || Boolean(problem)}>{busy ? "Saving…" : "Save activities"}</button>
          <Link className="button-quiet pa-cancel" href={`/dashboard/projects/${projectId}`}>Cancel</Link>
        </div>
        <p className="pd-card-note">Saving replaces the activity list for this project. The original PERT-CPM file is not changed.</p>
      </section>
    </div>
  );
}
