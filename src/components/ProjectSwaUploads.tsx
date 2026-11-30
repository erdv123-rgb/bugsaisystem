"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import { formatProjectDate } from "@/lib/project-home";
import Link from "next/link";
import { checksSummary, reportingPeriods, parseSwaDetail, parseSwaPreview, parseSwaUploads, percent, slippageText, swaFileUrl, swaUrl, swaViewPath } from "@/lib/swa-uploads";
import type { SwaDetail, SwaPreview, SwaUpload } from "@/lib/swa-uploads";

type Props = {
  projectId: string;
  /** The PERT-CPM's dates (else the project's): the reporting periods to choose from (start to the
   *  end of that month, then each month, to the schedule's end). */
  startDate: string;
  endDate?: string | null;
  /** The projects' local date (no period after it). */
  today: string;
};

// The manager uploads the project's SWA (Excel). Preview reads it and checks it against the
// PERT-CPM and the verified site logs (nothing is saved); Save makes it the official actual:
// progress takes the latest SWA on or before a date, adds the approved site-log work after it, and
// compares it with the PERT-CPM's planned % (slippage = actual - planned). The office keeps one SWA
// workbook and updates it every month: each month it is uploaded again (a sheet per month: the
// latest month's sheet is read, or the one picked); saving a date again replaces that date's SWA.
export default function ProjectSwaUploads({ projectId, startDate, endDate, today }: Props) {
  const periods = reportingPeriods(startDate, today, endDate);
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [asOf, setAsOf] = useState("");
  const [sheet, setSheet] = useState("");
  const [preview, setPreview] = useState<SwaPreview | null>(null);
  const [uploads, setUploads] = useState<SwaUpload[] | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  // The saved SWA opened from the list (click a row): its details, loaded once.
  const [openId, setOpenId] = useState("");
  const [details, setDetails] = useState<Record<string, SwaDetail | string>>({});

  useEffect(() => {
    let cancelled = false;
    void requestJson<unknown>(swaUrl(projectId), undefined, "The uploaded SWAs could not be loaded.").then((response) => {
      if (cancelled) return;
      if (!response.ok) return response.status === 401 ? router.replace("/") : setError(response.message);
      setUploads(parseSwaUploads(response.data) ?? []);
    });
    return () => { cancelled = true; };
  }, [projectId, router]);

  function form(extra: Record<string, string> = {}): FormData {
    const data = new FormData();
    if (file) data.append("file", file);
    // extra overrides the date and sheet chosen so far ("" = read them from the workbook again).
    for (const [key, value] of Object.entries({ as_of: asOf, sheet, ...extra })) if (value) data.append(key, value);
    return data;
  }

  async function runPreview(extra: Record<string, string> = {}) {
    if (!file) return setError("Choose the SWA Excel file first.");
    setBusy("preview");
    setError("");
    setStatus("");
    const response = await requestJson<unknown>(swaUrl(projectId, "preview"), { method: "POST", body: form(extra) }, "The SWA could not be read.");
    setBusy("");
    if (!response.ok) return response.status === 401 ? router.replace("/") : setError(response.message);
    const parsed = parseSwaPreview(response.data);
    if (!parsed) return setError("The answer could not be read. Try again.");
    setPreview(parsed);
    setAsOf(parsed.as_of);
    setSheet(parsed.sheet);
  }

  // The month chosen: with a file chosen, its preview reads that month's sheet of the workbook
  // (dated the period's last day), or the latest month for "From the sheet".
  function choosePeriod(value: string) {
    setAsOf(value);
    setPreview(null);
    if (file) void runPreview({ sheet: "", as_of: value });
  }

  async function save() {
    if (!file || !preview) return;
    const replacing = preview.replaces.length > 0
      ? ` It replaces the SWA already saved for ${formatProjectDate(preview.as_of)} (${preview.replaces.map((item) => item.filename).join(", ")}).`
      : "";
    if (!(await confirmDialog(`Progress will take its ${percent(preview.computed.actual_percent)} as the actual on ${formatProjectDate(preview.as_of)}.${replacing}`, { title: replacing ? "Replace this month's SWA?" : "Save this SWA?", okLabel: replacing ? "Replace SWA" : "Save SWA" }))) return;
    setBusy("save");
    setError("");
    const response = await requestJson<unknown>(swaUrl(projectId), { method: "POST", body: form({ file_hash: preview.file_hash, as_of: preview.as_of }) }, "The SWA could not be saved.");
    setBusy("");
    if (!response.ok) return response.status === 401 ? router.replace("/") : setError(response.message);
    const saved = parseSwaUploads([response.data])?.[0];
    if (saved) setUploads((current) => [saved, ...(current ?? []).filter((item) => item.as_of !== saved.as_of)].sort((a, b) => b.as_of.localeCompare(a.as_of)));
    setPreview(null);
    setFile(null);
    setAsOf("");
    setSheet("");
    if (input.current) input.current.value = "";
    setStatus(`Saved. Progress now takes the SWA as of ${formatProjectDate(saved?.as_of ?? "")} as the actual.`);
    router.refresh();
  }

  async function toggle(upload: SwaUpload) {
    if (openId === upload.id) return setOpenId("");
    setOpenId(upload.id);
    if (details[upload.id] && typeof details[upload.id] !== "string") return;
    const response = await requestJson<unknown>(swaUrl(projectId, upload.id), undefined, "The SWA could not be opened.");
    if (!response.ok && response.status === 401) return router.replace("/");
    const parsed = response.ok ? parseSwaDetail(response.data) : null;
    setDetails((current) => ({ ...current, [upload.id]: parsed ?? (response.ok ? "The SWA could not be read. Try again." : response.message) }));
  }

  async function remove(upload: SwaUpload) {
    if (!(await confirmDialog(`Delete the SWA as of ${formatProjectDate(upload.as_of)}? Progress goes back to the earlier SWA, or the site logs alone.`, { title: "Delete SWA", okLabel: "Delete", danger: true }))) return;
    setBusy(upload.id);
    setError("");
    const response = await requestJson<unknown>(swaUrl(projectId, upload.id), { method: "DELETE" }, "The SWA could not be deleted.");
    setBusy("");
    if (!response.ok) return response.status === 401 ? router.replace("/") : setError(response.message);
    setUploads((current) => (current ?? []).filter((item) => item.id !== upload.id));
    router.refresh();
  }

  return (
    <section className="pd-card swa-card" aria-label="Monthly Statement of Work Accomplished (SWA)">
      <h2>Monthly Statement of Work Accomplished (SWA)</h2>
      <div className="swa-form">
        <label>
          Monthly SWA Excel file (.xlsx)
          <input ref={input} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            onChange={(event) => { setFile(event.target.files?.[0] ?? null); setPreview(null); setSheet(""); setError(""); }} disabled={busy !== ""} />
        </label>
        <label>
          Reporting period (month)
          <select value={asOf} onChange={(event) => choosePeriod(event.target.value)} disabled={busy !== ""}>
            <option value="">From the sheet (latest month)</option>
            {asOf && !periods.some((period) => period.as_of === asOf) && <option value={asOf}>As of {formatProjectDate(asOf)} (from the sheet)</option>}
            {periods.map((period) => {
              const saved = uploads?.some((upload) => upload.as_of === period.as_of);
              return <option key={period.as_of} value={period.as_of}>{period.label}{saved ? " ✓ uploaded" : ""}</option>;
            })}
          </select>
          <small>Pick the month this SWA is for (the workbook sheet for that month is read), or leave it to read the latest month.</small>
        </label>
        <button type="button" className="pd-small-button" onClick={() => void runPreview({ sheet: "" })} disabled={busy !== "" || !file}>
          {busy === "preview" ? "Reading…" : "Preview"}
        </button>
      </div>
      {error && <p className="pd-location-error" role="alert">{error}</p>}
      {status && <p className="pd-card-note" role="status">{status}</p>}

      {preview && (
        <div className="swa-preview">
          <p className="pd-memo-meta">
            {preview.filename} · sheet &quot;{preview.sheet}&quot;{preview.detected.project_title ? ` · ${preview.detected.project_title}` : ""}
            {preview.detected.reporting_period ? ` · Reporting period: ${preview.detected.reporting_period}` : ""}
          </p>
          {preview.replaces.length > 0 && (
            <p className="pd-card-note swa-replaces" role="status">
              An SWA is already saved for {formatProjectDate(preview.as_of)} ({preview.replaces.map((item) => `${item.filename}, by ${item.uploaded_by}`).join("; ")}). Saving this one replaces it.
            </p>
          )}
          <SwaFigures data={preview} />
          <div className="pd-memo-actions">
            <button type="button" className="pd-small-button" onClick={() => void save()} disabled={busy !== "" || !preview.can_save}>
              {busy === "save" ? "Saving…" : "Save SWA"}
            </button>
            {!preview.can_save && <small>Fix the problem above (for example, upload the SWA of this project) before saving.</small>}
          </div>
        </div>
      )}

      <h3 className="pd-memo-heading">Uploaded monthly SWAs ({uploads?.length ?? 0})</h3>
      {uploads === null ? (
        <p className="pd-card-empty">Loading…</p>
      ) : uploads.length === 0 ? (
        <p className="pd-card-empty">No SWA uploaded yet: there is no actual progress until the SWA is uploaded (the daily logbooks are site records).</p>
      ) : (
        <div className="pd-memo-history">
          <table>
            <thead><tr><th>As of</th><th>Actual</th><th>This period</th><th>File</th><th>Checks</th><th>Uploaded</th><th /></tr></thead>
            <tbody>
              {uploads.map((upload, index) => {
                const open = openId === upload.id;
                const detail = details[upload.id];
                return (
                  <Fragment key={upload.id}>
                    <tr className={open ? "pd-report-row swa-row is-open" : "pd-report-row swa-row"} aria-expanded={open} title="Click to see its checks and items (the file name opens the Excel)"
                      onClick={(event) => { if (!(event.target as HTMLElement).closest("button, a")) void toggle(upload); }}>
                      <td>{formatProjectDate(upload.as_of)}{index === 0 ? " (latest)" : ""}</td>
                      <td>{percent(upload.actual_percent)}</td>
                      <td>{percent(upload.this_period_percent)}</td>
                      <td><Link className="swa-open-link" href={swaViewPath(projectId, upload.id)} title="Open the Excel file">{upload.filename}</Link></td>
                      <td><button type="button" className="swa-open-link" onClick={() => void toggle(upload)}>{checksSummary(upload.checks)}</button></td>
                      <td>{upload.uploaded_by}</td>
                      <td className="swa-row-actions">
                        {upload.has_file && <a className="pd-small-button" href={swaFileUrl(projectId, upload.id)} download title={`Download ${upload.filename}`}>Download</a>}
                        <button type="button" className="pd-small-button" onClick={() => void remove(upload)} disabled={busy !== ""}>Delete</button>
                      </td>
                    </tr>
                    {open && (
                      <tr className="swa-open-row">
                        <td colSpan={7}>
                          {detail === undefined ? <p className="pd-card-empty">Opening…</p>
                            : typeof detail === "string" ? <p className="pd-location-error" role="alert">{detail}</p>
                            : (
                              <div className="swa-preview">
                                <p className="pd-memo-meta">
                                  {detail.filename}{detail.sheet ? ` · sheet "${detail.sheet}"` : ""}{detail.detected.project_title ? ` · ${detail.detected.project_title}` : ""}
                                  {detail.detected.reporting_period ? ` · Reporting period: ${detail.detected.reporting_period}` : ""}
                                  {` · Uploaded by ${detail.uploaded_by}`}
                                </p>
                                <SwaFigures data={detail} />
                                {detail.has_file ? (
                                  <p className="pd-card-note">
                                    <a className="pd-link-button" href={swaFileUrl(projectId, detail.id)} download>Download the Excel ({detail.filename})</a>
                                  </p>
                                ) : (
                                  <p className="pd-card-note">This SWA was uploaded before the Excel files were kept, so only what was read from it is shown. Upload it again (same reporting date) to keep its Excel file.</p>
                                )}
                              </div>
                            )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}


type FiguresData = Pick<SwaDetail, "as_of" | "planned_percent" | "computed" | "checks" | "items">;

// The SWA's figures, checks and items: in the preview, and for a saved SWA opened from the list.
function SwaFigures({ data }: { data: FiguresData }) {
  return (
    <>
      <dl className="swa-figures">
        <div><dt>As of</dt><dd>{formatProjectDate(data.as_of)}</dd></div>
        <div><dt>Planned (PERT-CPM)</dt><dd>{percent(data.planned_percent)}</dd></div>
        <div><dt>Actual (SWA)</dt><dd>{percent(data.computed.actual_percent)}</dd></div>
        <div><dt>Slippage</dt><dd>{data.computed.actual_percent === null ? "—" : slippageText(data.computed.actual_percent, data.planned_percent)}</dd></div>
        <div><dt>This period</dt><dd>{percent(data.computed.this_period_percent)}</dd></div>
        <div><dt>Items</dt><dd>{data.computed.items}</dd></div>
      </dl>
      <p className="pd-card-note">
        {data.computed.actual_percent === null
          ? "The SWA has no printed total accomplishment to date: encode it on the SWA, then upload it again."
          : data.computed.actual_from === "printed_total"
            ? "Actual: the SWA's total accomplishment to date, as encoded. Every value below is as encoded on the SWA (blank cells stay blank)."
            : "Actual: this older upload's total was computed from its quantities. Upload the SWA again to use its printed total."}
      </p>
      <h3 className="swa-checks-title">Checks: {checksSummary(data.checks)}</h3>
      {data.checks.length > 0 && (
        <ul className="swa-checks">
          {data.checks.map((check) => (
            <li key={check.code} className={check.level === "error" ? "swa-error" : "swa-warning"}>{check.message}</li>
          ))}
        </ul>
      )}
      <details className="swa-items">
        <summary>Items read ({data.items.length})</summary>
        <div className="pd-memo-history">
          <table>
            <thead><tr><th>Item No.</th><th>Description</th><th>Quantity</th><th>To date</th><th>% done</th><th>Wt.%</th></tr></thead>
            <tbody>
              {data.items.map((item, index) => (
                <tr key={`${item.item_no}-${index}`}>
                  <td>{item.item_no}</td><td>{item.description}</td>
                  <td>{item.quantity === null ? "" : item.quantity.toLocaleString("en-US")} {item.unit}</td><td>{item.to_date === null ? "" : item.to_date.toLocaleString("en-US")}</td>
                  <td>{percent(item.percent_done)}</td><td>{item.weight === null ? "" : item.weight.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}
