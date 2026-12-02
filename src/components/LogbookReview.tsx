"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useRouter } from "next/navigation";
import LogbookDocument from "@/components/forms/LogbookDocument";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import {
  acceptSuggestion, confirmed, countProblem, declineSuggestion, edited, hasSuggestion, LOGBOOK_STATUS_LABELS, logbookFileUrl, logbooksPagePath, logbookUrl,
  logbookVerifyUrl, openSuggestions, slotLabel, typed, valuesNeedingReview, verifiedMessage, WEATHER_SLOTS,
} from "@/lib/daily-logbooks";
import type { LogbookDetail } from "@/lib/daily-logbooks";
import { ACTIVITY_CATEGORY_PAIRS, CONCERNS, EQUIPMENT_LEFT, EQUIPMENT_RIGHT, MANPOWER_LEFT, MANPOWER_RIGHT, VISITOR_GENDERS, WEATHER_CONDITIONS } from "@/lib/forms/definitions";
import type { WeatherKey } from "@/lib/forms/definitions";
import type { Extracted } from "@/lib/forms/extracted";
import type { EquipmentStatusKey, FormProject, LogbookData } from "@/lib/forms/form-data";
import { formatProjectDate } from "@/lib/project-home";
import { pertCpmPreviewKind } from "@/lib/project-detail";
import "@/styles/forms/forms.css";
import "@/styles/dashboards/project-logbooks.css";

type Props = {
  projectId: string;
  project: FormProject;
  logbook: LogbookDetail;
  /** The project's site engineer may correct and verify an unverified logbook (the backend checks again). */
  canEdit: boolean;
};

const EQUIPMENT_STATUS_OPTIONS: { value: EquipmentStatusKey; label: string }[] = [
  { value: "operational", label: "✓ Operational" },
  { value: "idle", label: "Idle (blank box)" },
  { value: "breakdown", label: "x Breakdown" },
  { value: "not_applicable", label: "N/A Not applicable" },
];
const ACTIVITY_LINES: Record<string, number> = Object.fromEntries(
  ACTIVITY_CATEGORY_PAIRS.flatMap((pair, block) => pair.map((category) => [category, block === 3 ? 5 : 6])),
);
const MAX_MANPOWER_OTHERS = 2;
const MAX_EQUIPMENT_OTHERS = 4;
const MAX_VISITORS = 15;
const emptyVisitor = () => ({ name: typed(""), position: typed(""), company: typed(""), gender: typed("") });
const equipmentOthers = (draft: LogbookData) => (draft.equipmentOthers ??= []);

// Review of one Daily Logbook: the original scan beside the values read from it. Values below
// the review threshold are highlighted; the site engineer corrects them, or confirms them as
// read, before verifying. The official form below shows the same values in place.
export default function LogbookReview({ projectId, project, logbook, canEdit }: Props) {
  const router = useRouter();
  const [data, setData] = useState<LogbookData>(logbook.data);
  const [status, setStatus] = useState(logbook.status);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const editable = canEdit && status === "needs_review";
  const threshold = logbook.review_threshold;
  const pending = valuesNeedingReview(data, threshold);
  const suggestions = openSuggestions(data);
  const preview = pertCpmPreviewKind(logbook.file.content_type);
  const scanUrl = logbookFileUrl(projectId, logbook.id);

  const update = (change: (draft: LogbookData) => void) => {
    setData((current) => {
      const next = structuredClone(current);
      change(next);
      return next;
    });
    setMessage("");
  };

  const field = (label: string, value: Extracted | undefined, onChange: (next: Extracted) => void, options: { count?: boolean; multiline?: boolean; maxLength?: number; review?: boolean } = {}) => (
    <Field label={label} field={value} threshold={threshold} disabled={!editable} onChange={onChange} {...options} />
  );

  async function save(verify: boolean) {
    if (verify && !(await confirmDialog("A verified logbook can no longer be changed or replaced.", { title: "Verify this logbook?", okLabel: "Verify" }))) return;
    setBusy(verify ? "verify" : "save");
    setProblem("");
    setMessage("");
    const response = await requestJson<LogbookDetail>(
      verify ? logbookVerifyUrl(projectId, logbook.id) : logbookUrl(projectId, logbook.id),
      { method: verify ? "POST" : "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ data }) },
      verify ? "The logbook could not be verified." : "The corrections could not be saved.",
    );
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    setData(response.data.data);
    setStatus(response.data.status);
    setMessage(verify ? verifiedMessage(response.data.line_matching) : "Corrections saved. The logbook still needs to be verified.");
    router.refresh();
  }

  async function remove() {
    if (!(await confirmDialog("The logbook and its scan are removed.", { title: "Delete this unverified logbook?", okLabel: "Delete", danger: true }))) return;
    setBusy("delete");
    setProblem("");
    const response = await requestJson<{ deleted: string }>(logbookUrl(projectId, logbook.id), { method: "DELETE" }, "The logbook could not be deleted.");
    if (!response.ok) {
      setBusy("");
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    router.push(logbooksPagePath(projectId));
    router.refresh();
  }

  const equipmentRow = (name: string) => {
    const row = data.equipment[name];
    return (
      <div key={name} className="lb-row">
        <span className="lb-row-name">{name}</span>
        <StatusSelect
          value={row?.status}
          disabled={!editable}
          allowNone
          onChange={(next) => update((draft) => {
            if (next === null) delete draft.equipment[name];
            else draft.equipment[name] = { status: next, units: draft.equipment[name]?.units ?? typed("") };
          })}
        />
        {field("No. of units", row?.units, (next) => update((draft) => {
          draft.equipment[name] = { status: draft.equipment[name]?.status ?? { value: "idle", confidence: 1 }, units: next };
        }), { count: true, maxLength: 4 })}
      </div>
    );
  };

  return (
    <>
      <section className="pd-card no-print" aria-label="Logbook status">
        <div className="pd-card-head">
          <h2>Logbook for {formatProjectDate(logbook.log_date)}</h2>
          <strong className={`lb-badge lb-${status}`}>{LOGBOOK_STATUS_LABELS[status]}</strong>
        </div>
        <p className="pd-card-sub">
          Uploaded by {logbook.uploaded_by}
        </p>
        {status === "needs_review" && (
          <p className="pd-card-note">
            {pending.length === 0
              ? "Every value has been checked. The logbook can be verified."
              : `${pending.length} ${pending.length === 1 ? "value is" : "values are"} below ${Math.round(threshold * 100)}% confidence and highlighted (CL No. and "Others (Specify)" only). Correct each one, or confirm it as read, after checking it against the scan. The other values are kept as read.`}
          </p>
        )}
        {status === "needs_review" && suggestions.length > 0 && (
          <p className="pd-card-note">
            {suggestions.length} suggested {suggestions.length === 1 ? "correction" : "corrections"} (spelling and construction abbreviations) {suggestions.length === 1 ? "is" : "are"} shown under the values as written. Use or decline each one; a suggestion not used is dropped when the logbook is verified.
          </p>
        )}
        {logbook.extraction_issues.length > 0 && (
          <details className="pd-ai-details">
            <summary>{logbook.extraction_issues.length} {logbook.extraction_issues.length === 1 ? "problem" : "problems"} found when the automatic reading was checked</summary>
            <ul>{logbook.extraction_issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul>
          </details>
        )}
        {logbook.ocr_text && (
          <details className="pd-ai-details">
            <summary>OCR text (as transcribed from the scan)</summary>
            <pre className="lb-ocr">{logbook.ocr_text}</pre>
          </details>
        )}
      </section>

      <div className="lb-review no-print">
        <section className="pd-card lb-scan" aria-label="Original scan">
          <h2>Original scan</h2>
          <ScanPreview
            url={scanUrl}
            kind={preview}
            title={`Scanned logbook ${logbook.file.filename}`}
            alt={`Scanned logbook sheet for ${formatProjectDate(logbook.log_date)}`}
            filename={logbook.file.filename}
          />
        </section>

        <section className="pd-card lb-fields" aria-label="Values read from the scan">
          <h2>{editable ? "Review the values" : "Values read from the scan"}</h2>
          <fieldset disabled={!editable || busy !== ""} className="lb-fieldset">
            <Group title="Header">
              {field("CL No.", data.clNo, (next) => update((draft) => { draft.clNo = next; }), { maxLength: 50, review: true })}
              {field("Date (as written)", data.date, (next) => update((draft) => { draft.date = next; }), { maxLength: 100 })}
            </Group>

            <Group title="Weather (A.M. outer circle, P.M. inner circle)">
              {data.weatherUnread && (
                <div className="lb-unread" role="status">
                  <p>The weather clock could not be read automatically. Enter the coloured hours from the scan, or confirm that the clock is blank.</p>
                  {editable && <button type="button" className="lb-confirm" onClick={() => update((draft) => { delete draft.weatherUnread; })}>Weather checked against the scan</button>}
                </div>
              )}
              <div className="lb-weather">
                {WEATHER_SLOTS.map((slot) => {
                  return (
                    <div key={slot} className="lb-slot">
                      <label>
                        <span>{slotLabel(slot)}</span>
                        <select
                          value={data.weather[slot] ?? ""}
                          onChange={(event) => update((draft) => {
                            const value = event.target.value as WeatherKey | "";
                            delete draft.weatherUnread; // the site engineer is entering the weather from the scan
                            if (value) {
                              draft.weather[slot] = value;
                              draft.weatherConfidence[slot] = 1;
                            } else {
                              delete draft.weather[slot];
                              delete draft.weatherConfidence[slot];
                            }
                          })}
                        >
                          <option value="">—</option>
                          {WEATHER_CONDITIONS.map((condition) => <option key={condition.key} value={condition.key}>{condition.legend}</option>)}
                        </select>
                      </label>
                    </div>
                  );
                })}
              </div>
            </Group>

            <Group title="Manpower on site (No.)">
              <div className="lb-grid">
                {[...MANPOWER_LEFT, ...MANPOWER_RIGHT].map((role) => (
                  <div key={role}>{field(role, data.manpower[role], (next) => update((draft) => { draft.manpower[role] = next; }), { count: true, maxLength: 4 })}</div>
                ))}
              </div>
              {data.manpowerOthers.map((row, index) => (
                <div key={index} className="lb-row">
                  {field(`Others (specify) ${index + 1}`, row.name, (next) => update((draft) => { draft.manpowerOthers[index].name = next; }), { maxLength: 100, review: true })}
                  {field("No.", row.count, (next) => update((draft) => { draft.manpowerOthers[index].count = next; }), { count: true, maxLength: 4, review: true })}
                  {editable && <button type="button" className="button-quiet lb-remove" onClick={() => update((draft) => { draft.manpowerOthers.splice(index, 1); })}>Remove</button>}
                </div>
              ))}
              {editable && data.manpowerOthers.length < MAX_MANPOWER_OTHERS && (
                <button type="button" className="button-quiet lb-add" onClick={() => update((draft) => { draft.manpowerOthers.push({ name: typed(""), count: typed("") }); })}>Add an &ldquo;Others&rdquo; role</button>
              )}
            </Group>

            <Group title="Equipment on site (status and no. of units)">
              {[...EQUIPMENT_LEFT, ...EQUIPMENT_RIGHT].map(equipmentRow)}
              {(data.equipmentOthers ?? []).map((row, index) => (
                <div key={`other-${index}`} className="lb-row">
                  {field(`Others (specify) ${index + 1}`, row.name, (next) => update((draft) => { equipmentOthers(draft)[index].name = next; }), { maxLength: 100, review: true })}
                  <StatusSelect value={row.status} threshold={threshold} review disabled={!editable} onChange={(next) => update((draft) => { if (next) equipmentOthers(draft)[index].status = next; })} />
                  {field("No. of units", row.units, (next) => update((draft) => { equipmentOthers(draft)[index].units = next; }), { count: true, maxLength: 4, review: true })}
                  {editable && <button type="button" className="button-quiet lb-remove" onClick={() => update((draft) => { equipmentOthers(draft).splice(index, 1); })}>Remove</button>}
                </div>
              ))}
              {editable && (data.equipmentOthers ?? []).length < MAX_EQUIPMENT_OTHERS && (
                <button type="button" className="button-quiet lb-add" onClick={() => update((draft) => { equipmentOthers(draft).push({ name: typed(""), status: { value: "idle", confidence: 1 }, units: typed("") }); })}>Add &ldquo;Others&rdquo; equipment</button>
              )}
            </Group>

            <Group title="Construction activities">
              {ACTIVITY_CATEGORY_PAIRS.flat().map((category) => {
                const lines = data.activities[category] ?? [];
                return (
                  <div key={category} className="lb-activity">
                    <h4>{category}</h4>
                    {lines.map((line, index) => (
                      <div key={index} className="lb-row">
                        {field(`Line ${index + 1}`, line, (next) => update((draft) => { draft.activities[category][index] = next; }), { maxLength: 500 })}
                        {editable && <button type="button" className="button-quiet lb-remove" onClick={() => update((draft) => { draft.activities[category].splice(index, 1); })}>Remove</button>}
                      </div>
                    ))}
                    {lines.length === 0 && !editable && <p className="lb-none">Nothing written.</p>}
                    {editable && lines.length < ACTIVITY_LINES[category] && (
                      <button type="button" className="button-quiet lb-add" onClick={() => update((draft) => { (draft.activities[category] ??= []).push(typed("")); })}>Add a line</button>
                    )}
                  </div>
                );
              })}
            </Group>

            <Group title="Visitors on-site">
              {data.visitors.length === 0 && !editable && <p className="lb-none">No visitors written.</p>}
              {data.visitors.map((visitor, index) => (
                <div key={index} className="lb-row lb-visitor">
                  {field("Name", visitor.name, (next) => update((draft) => { draft.visitors[index].name = next; }), { maxLength: 150 })}
                  {field("Position/ Designation", visitor.position, (next) => update((draft) => { draft.visitors[index].position = next; }), { maxLength: 150 })}
                  {field("Company", visitor.company, (next) => update((draft) => { draft.visitors[index].company = next; }), { maxLength: 150 })}
                  <div className="lb-field">
                    <label>
                      <span>Gender</span>
                      <select value={visitor.gender.value} onChange={(event) => update((draft) => { draft.visitors[index].gender = typed(event.target.value); })}>
                        <option value="">—</option>
                        {VISITOR_GENDERS.map((gender) => <option key={gender} value={gender}>{gender}</option>)}
                      </select>
                    </label>
                  </div>
                  {editable && <button type="button" className="button-quiet lb-remove" onClick={() => update((draft) => { draft.visitors.splice(index, 1); })}>Remove</button>}
                </div>
              ))}
              {editable && data.visitors.length < MAX_VISITORS && (
                <button type="button" className="button-quiet lb-add" onClick={() => update((draft) => { draft.visitors.push(emptyVisitor()); })}>Add a visitor</button>
              )}
            </Group>

            <Group title="Project concerns">
              {CONCERNS.logbook.map((label) => (
                <div key={label}>{field(label.replace(/:$/, ""), data.concerns[label], (next) => update((draft) => { draft.concerns[label] = next; }), { multiline: true, maxLength: 2000 })}</div>
              ))}
            </Group>
          </fieldset>

          {editable && (
            <div className="lb-actions">
              <button type="button" className="pd-small-button" onClick={() => save(false)} disabled={busy !== ""}>{busy === "save" ? "Saving…" : "Save corrections"}</button>
              <button type="button" className="pd-small-button" onClick={() => save(true)} disabled={busy !== "" || pending.length > 0} title={pending.length > 0 ? "Review the highlighted values first" : undefined}>
                {busy === "verify" ? "Verifying…" : "Verify logbook"}
              </button>
              <button type="button" className="button-quiet" onClick={remove} disabled={busy !== ""}>{busy === "delete" ? "Deleting…" : "Delete draft"}</button>
            </div>
          )}
          {editable && pending.length > 0 && <p className="pd-card-note" role="status">Verify is available after the {pending.length} highlighted {pending.length === 1 ? "value is" : "values are"} corrected or confirmed.</p>}
          {message && <p className="pd-card-note" role="status">{message}</p>}
          {problem && <p className="pd-location-error" role="alert">{problem}</p>}
        </section>
      </div>

      <section className="pd-card lb-official" aria-label="Official form">
        <h2 className="no-print">Daily Construction Logbook Sheet (SD-ECO-ECO-008, Rev. 00)</h2>
        <p className="pd-card-sub no-print">The values above, placed on the official form{status === "needs_review" ? " (highlighted values are not verified yet)" : ""}.</p>
        <div className="lb-form">
          <LogbookDocument extracted={{ project, data }} />
        </div>
      </section>
    </>
  );
}

type ScanState = { kind: "loading" } | { kind: "ready"; src: string } | { kind: "missing"; message: string };

// The stored scan, loaded once through this app's server. When the file is gone (for example a
// scan uploaded before files were kept in the database), a plain message is shown instead of the
// server's error text.
function ScanPreview({ url, kind, title, alt, filename }: { url: string; kind: "pdf" | "image" | "download"; title: string; alt: string; filename: string }) {
  const [scan, setScan] = useState<ScanState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = "";
    (async () => {
      try {
        const response = await fetch(url, { cache: "no-store", signal: controller.signal });
        if (!response.ok) {
          const message = response.status === 404
            ? "The scan file is missing. It was likely lost before uploads were kept in the database. Delete this logbook and upload the scan again (only an unverified logbook can be deleted)."
            : response.status === 401
              ? "Your session has ended. Sign in again to view the scan."
              : "The scan could not be loaded. Please try again later.";
          return setScan({ kind: "missing", message });
        }
        objectUrl = URL.createObjectURL(await response.blob());
        setScan({ kind: "ready", src: objectUrl });
      } catch {
        if (!controller.signal.aborted) setScan({ kind: "missing", message: "The scan could not be loaded. Please try again later." });
      }
    })();
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  if (scan.kind === "loading") return <p className="pd-card-note" role="status">Loading the scan…</p>;
  if (scan.kind === "missing") return <p className="pd-location-error" role="alert">{scan.message}</p>;
  return (
    <>
      {kind === "pdf" && <iframe className="lb-scan-frame" src={scan.src} title={title} />}
      {/* eslint-disable-next-line @next/next/no-img-element -- the stored scan, shown unchanged */}
      {kind === "image" && <img className="lb-scan-image" src={scan.src} alt={alt} />}
      <p className="pd-card-note"><a href={url} target="_blank" rel="noopener">Open the scan in a new tab</a> ({filename})</p>
    </>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="lb-group">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

type FieldProps = {
  label: string;
  field: Extracted | undefined;
  threshold: number;
  disabled: boolean;
  onChange: (next: Extracted) => void;
  count?: boolean;
  multiline?: boolean;
  maxLength?: number;
  /** Only the CL No. and the "Others (Specify)" rows are reviewed (highlighted below the threshold,
   *  "Confirm as read"); every other value is kept as read. */
  review?: boolean;
};

/** One value, as read. A reviewed value (CL No., "Others (Specify)") below the threshold is
 *  highlighted with "Confirm as read"; any suggested correction is shown for the site engineer. */
function Field({ label, field, threshold, disabled, onChange, count = false, multiline = false, maxLength, review = false }: FieldProps) {
  const value = field?.value ?? "";
  const low = review && field !== undefined && field.confidence < threshold ? field : null;
  const issue = count ? countProblem(value) : null;
  const props = { value, maxLength, onChange: (event: { target: { value: string } }) => onChange(edited(field, event.target.value)) };
  return (
    <div className={`lb-field${low ? " lb-low" : ""}`}>
      <label>
        <span>
          {label}
          {low && <em> ({Math.round(low.confidence * 100)}% confidence)</em>}
        </span>
        {multiline ? <textarea rows={2} {...props} /> : <input inputMode={count ? "numeric" : undefined} {...props} />}
      </label>
      {low && !disabled && <button type="button" className="lb-confirm" onClick={() => onChange(confirmed(low))}>Confirm as read</button>}
      {hasSuggestion(field) && (
        <div className="lb-suggestion">
          <p><span>Suggested:</span> {field.suggestion}</p>
          {!disabled && (
            <div className="lb-suggestion-actions">
              <button type="button" className="lb-confirm" onClick={() => onChange(acceptSuggestion(field))}>Use suggestion</button>
              <button type="button" className="lb-confirm" onClick={() => onChange(declineSuggestion(field))}>Keep as written</button>
            </div>
          )}
        </div>
      )}
      {issue && <small className="lb-issue">{issue}</small>}
    </div>
  );
}

type StatusField = LogbookData["equipment"][string]["status"];

type StatusProps = { value: StatusField | undefined; disabled: boolean; allowNone?: boolean; threshold?: number; review?: boolean; onChange: (next: StatusField | null) => void };

// The equipment status, as read. Reviewed ("Confirm as read" below the threshold) only on an
// "Others (Specify)" row; the official rows are kept as read.
function StatusSelect({ value, disabled, allowNone = false, threshold = 0, review = false, onChange }: StatusProps) {
  const low = review && value !== undefined && value.confidence < threshold ? value : null;
  return (
    <div className={`lb-field${low ? " lb-low" : ""}`}>
      <label>
        <span>Status{low && <em> ({Math.round(low.confidence * 100)}% confidence)</em>}</span>
        <select value={value?.value ?? ""} onChange={(event) => onChange(event.target.value ? { value: event.target.value as EquipmentStatusKey, confidence: 1 } : null)}>
          {(allowNone || !value) && <option value="">Not on site</option>}
          {EQUIPMENT_STATUS_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </label>
      {low && !disabled && <button type="button" className="lb-confirm" onClick={() => onChange({ value: low.value, confidence: 1 })}>Confirm as read</button>}
    </div>
  );
}
