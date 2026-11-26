"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import { manilaDate } from "@/lib/local-date";
import { formatProjectDate } from "@/lib/project-home";
import { userLabel } from "@/lib/project-assignment";
import type { ProjectMember } from "@/lib/project-assignment";
import {
  bodyProblem,
  CATCH_UP_TITLE,
  dailyPayload,
  MEMO_TYPES,
  memorandaUrl,
  memorandumSummary,
  NOTES_MAX,
  notesProblem,
  notesRule,
  parseMemoranda,
  parseMemorandum,
  POLL_INTERVAL_MS,
  readLabel,
  splitMemoranda,
} from "@/lib/memoranda";
import type { Memorandum, MemoType } from "@/lib/memoranda";
import { letterDocument, letterFileName } from "@/lib/letter-export";
import DownloadButtons from "./DownloadButtons";

type Props = {
  projectId: string;
  /** Loaded with the page; null when that failed (error says why). */
  initial: Memorandum[] | null;
  initialError?: string;
  canEdit: boolean;
  contractors: ProjectMember[];
  /** Verified logbook dates (YYYY-MM-DD), newest first. */
  dates: string[];
  catchUpPossible: boolean;
};

const JSON_HEADERS = { "Content-Type": "application/json" };

// The manager's memoranda to the contractor (only the manager sees this section): a Daily Memo of
// one of nine types for a verified logbook's date, or the Catch-up Plan Memorandum. Generate
// shows "Generating…" until the letter is ready (this section asks again every few seconds), then
// the letter itself as a preview to edit, send or delete. The data check runs on the server and
// is never shown; a letter that fails it is simply not created. Sent letters stay as history until
// the manager deletes one (with the contractor's copy and notification).
export default function ProjectMemoranda({ projectId, initial, initialError = "", canEdit, contractors, dates, catchUpPossible }: Props) {
  const router = useRouter();
  const [items, setItems] = useState<Memorandum[]>(initial ?? []);
  const [error, setError] = useState(initialError);
  const [busy, setBusy] = useState(false);
  const [memoType, setMemoType] = useState<MemoType>("site_report");
  const [memoDate, setMemoDate] = useState(dates[0] ?? "");
  const [notes, setNotes] = useState("");
  const [recipient, setRecipient] = useState(contractors.length === 1 ? contractors[0].user_id : "");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const rule = notesRule(memoType);

  const load = useCallback(async () => {
    const response = await requestJson<unknown>(memorandaUrl(projectId), undefined, "The memoranda could not be loaded.");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    setItems(parseMemoranda(response.data) ?? []);
  }, [projectId, router]);

  // While a letter is being generated, ask again every few seconds (state is set in the timer's
  // callback, never in the effect itself).
  useEffect(() => {
    if (!items.some((item) => item.status === "generating")) return;
    timer.current = setTimeout(() => void load(), POLL_INTERVAL_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [items, load]);

  function replace(item: Memorandum) {
    setItems((current) => [item, ...current.filter((other) => other.id !== item.id)].sort((a, b) => b.created_at.localeCompare(a.created_at)));
  }

  function remove(id: string) {
    setItems((current) => current.filter((other) => other.id !== id));
  }

  async function start(payload: object) {
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(memorandaUrl(projectId), { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(payload) }, "The letter could not be started.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    const item = parseMemorandum(response.data);
    if (item) replace(item);
    setNotes("");
  }

  function generateDaily() {
    const problem = notesProblem(memoType, notes);
    if (problem) return setError(problem);
    void start(dailyPayload(memoType, memoDate, notes, recipient));
  }

  const { working, sent } = splitMemoranda(items);
  return (
    <section className="pd-card pd-memo" aria-label="Memoranda">
      <h2>Memoranda</h2>
      <p className="pd-card-sub">
        Letters to the contractor, written from this project&apos;s verified data. Generate one, check the letter, edit it if
        needed, then send it; the contractor reads it in their notifications.
      </p>

      {canEdit && (
        <div className="pd-memo-choices">
          <div className="pd-memo-choice">
            <h3>Daily Memo</h3>
            <label>
              Type
              <select value={memoType} onChange={(event) => setMemoType(event.target.value as MemoType)} disabled={busy}>
                {MEMO_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}
              </select>
            </label>
            <label>
              Logbook date
              <select value={memoDate} onChange={(event) => setMemoDate(event.target.value)} disabled={busy || dates.length === 0}>
                {dates.length === 0 && <option value="">No verified logbook yet</option>}
                {dates.map((day) => <option key={day} value={day}>{formatProjectDate(day)}</option>)}
              </select>
            </label>
            {rule !== "none" && (
              <label className="pd-memo-notes">
                {rule === "required" ? "Notes (required)" : "Notes (optional)"}
                <textarea value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={NOTES_MAX} rows={3} disabled={busy} />
                <span className="pd-card-note">
                  {rule === "required"
                    ? "The system has no data for this memo: the letter is written only from these notes."
                    : "Added to the concerns written in the logbook of this date."}
                </span>
              </label>
            )}
            <button type="button" className="pd-small-button" onClick={generateDaily} disabled={busy || !memoDate || (rule === "required" && !notes.trim())}>
              Generate
            </button>
          </div>
          <div className="pd-memo-choice">
            <h3>{CATCH_UP_TITLE}</h3>
            <p className="pd-card-note">
              {catchUpPossible ? "For the activities behind schedule as of today." : "Offered when an activity is behind schedule or late on the critical path."}
            </p>
            <button type="button" className="pd-small-button" onClick={() => void start({ kind: "catch_up_plan", recipient_id: recipient || null })} disabled={busy || !catchUpPossible}>
              Generate
            </button>
          </div>
          <label className="pd-memo-recipient">
            Contractor
            <select value={recipient} onChange={(event) => setRecipient(event.target.value)} disabled={busy}>
              <option value="">Choose later</option>
              {contractors.map((member) => <option key={member.user_id} value={member.user_id}>{userLabel(member)}</option>)}
            </select>
          </label>
        </div>
      )}
      {error && <p className="pd-location-error" role="alert">{error}</p>}

      {working.length > 0 && (
        <ol className="pd-memo-list">
          {working.map((item) => (
            <MemorandumDraft key={item.id} item={item} projectId={projectId} canEdit={canEdit} contractors={contractors} onChange={replace} onRemove={remove} />
          ))}
        </ol>
      )}

      <h3 className="pd-memo-heading">Sent letters ({sent.length})</h3>
      {sent.length === 0 ? (
        <p className="pd-card-empty">Nothing has been sent to the contractor yet.</p>
      ) : (
        <SentHistory items={sent} projectId={projectId} canEdit={canEdit} onRemove={remove} />
      )}
    </section>
  );
}

type DraftProps = {
  item: Memorandum;
  projectId: string;
  canEdit: boolean;
  contractors: ProjectMember[];
  onChange: (item: Memorandum) => void;
  onRemove: (id: string) => void;
};

// A letter being generated, not created (Try again or Delete), or ready: the letter itself as
// the preview, with Edit, Send and Delete.
function MemorandumDraft({ item, projectId, canEdit, contractors, onChange, onRemove }: DraftProps) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [subject, setSubject] = useState(item.subject ?? "");
  const [body, setBody] = useState(item.body ?? "");
  const [recipient, setRecipient] = useState(item.recipient_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const editable = canEdit && item.can_edit;

  async function call(url: string, init: RequestInit, fallback: string): Promise<unknown | null> {
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(url, init, fallback);
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) router.replace("/");
      else setError(response.message);
      return null;
    }
    return response.data;
  }

  async function save() {
    const problem = bodyProblem(body);
    if (problem) return setError(problem);
    const data = await call(memorandaUrl(projectId, item.id), { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify({ subject, body, recipient_id: recipient || null }) }, "The changes could not be saved.");
    const updated = parseMemorandum(data);
    if (updated) {
      onChange(updated);
      setEditing(false);
    }
  }

  async function tryAgain() {
    const updated = parseMemorandum(await call(memorandaUrl(projectId, item.id, "regenerate"), { method: "POST" }, "The letter could not be started."));
    if (updated) onChange(updated);
  }

  async function discard() {
    if (!(await confirmDialog("Delete this letter? This cannot be undone.", { title: "Delete letter", okLabel: "Delete", danger: true }))) return;
    if ((await call(memorandaUrl(projectId, item.id), { method: "DELETE" }, "The letter could not be deleted.")) !== null) onRemove(item.id);
  }

  async function send() {
    const to = contractors.find((member) => member.user_id === (recipient || item.recipient_id));
    if (!to) return setError("Choose the contractor to send it to.");
    if (!(await confirmDialog(`Send this ${item.title} to ${userLabel(to)}? It cannot be edited after sending.`, { title: "Send letter", okLabel: "Send" }))) return;
    const updated = parseMemorandum(await call(memorandaUrl(projectId, item.id, "send"), { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ recipient_id: to.user_id }) }, "The letter could not be sent."));
    if (updated) onChange(updated); // it moves to the sent letters
  }

  return (
    <li className={`pd-memo-item pd-memo-${item.status}`}>
      <p className="pd-memo-meta">{memorandumSummary(item)}</p>
      {item.status === "generating" && <p className="pd-card-note" role="status">Generating… This can take up to two minutes.</p>}
      {item.status === "failed" && <p className="pd-location-error" role="alert">{item.error ?? "The letter could not be created. Try again."}</p>}

      {item.status === "draft" && (editing ? (
        <div className="pd-memo-editor">
          <label>Subject<input value={subject} onChange={(event) => setSubject(event.target.value)} maxLength={200} disabled={busy} /></label>
          <label>
            Contractor
            <select value={recipient} onChange={(event) => setRecipient(event.target.value)} disabled={busy}>
              <option value="">Choose later</option>
              {contractors.map((member) => <option key={member.user_id} value={member.user_id}>{userLabel(member)}</option>)}
            </select>
          </label>
          <label>Letter body (the letterhead, address, salutation and signature are added when it is sent)<textarea className="pd-memo-edit" value={body} onChange={(event) => setBody(event.target.value)} disabled={busy} /></label>
        </div>
      ) : (
        <pre className="pd-memo-text">{item.letter ?? item.body}</pre>
      ))}
      {item.status === "draft" && !editing && (
        <div className="pd-memo-actions">
          <DownloadButtons document={() => letterDocument(item)} docxName={letterFileName(item, "docx")} pdfName={letterFileName(item, "pdf")} />
        </div>
      )}

      {editable && (
        <div className="pd-memo-actions">
          {item.status === "draft" && (editing ? (
            <>
              <button type="button" className="pd-small-button" onClick={() => void save()} disabled={busy}>Save changes</button>
              <button type="button" className="pd-small-button" onClick={() => { setEditing(false); setBody(item.body ?? ""); setSubject(item.subject ?? ""); }} disabled={busy}>Cancel</button>
            </>
          ) : (
            <>
              <button type="button" className="pd-small-button" onClick={() => setEditing(true)} disabled={busy}>Edit</button>
              <button type="button" className="pd-small-button" onClick={() => void send()} disabled={busy || contractors.length === 0}>Send</button>
            </>
          ))}
          {item.status === "failed" && <button type="button" className="pd-small-button" onClick={() => void tryAgain()} disabled={busy}>Try again</button>}
          <button type="button" className="pd-small-button" onClick={() => void discard()} disabled={busy}>Delete</button>
        </div>
      )}
      {error && <p className="pd-location-error" role="alert">{error}</p>}
    </li>
  );
}

type SentProps = { items: Memorandum[]; projectId: string; canEdit: boolean; onRemove: (id: string) => void };

// The letters sent to the contractor: date, type, recipient and whether it was read; a row opens
// the letter as it was sent. The manager may delete one: its letter and the contractor's
// notification go with it.
function SentHistory({ items, projectId, canEdit, onRemove }: SentProps) {
  const router = useRouter();
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const shown = items.find((item) => item.id === open);

  async function remove(item: Memorandum) {
    if (!(await confirmDialog("Delete this sent letter and the contractor's copy? This cannot be undone.", { title: "Delete sent letter", okLabel: "Delete", danger: true }))) return;
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(memorandaUrl(projectId, item.id), { method: "DELETE" }, "The letter could not be deleted.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    if (open === item.id) setOpen(null);
    onRemove(item.id);
  }

  return (
    <>
      {error && <p className="pd-location-error" role="alert">{error}</p>}
      <div className="pd-memo-history">
        <table>
          <thead>
            <tr><th>Sent</th><th>Type</th><th>To</th><th>Status</th><th>Letter</th></tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className={open === item.id ? "pd-memo-open" : undefined}>
                <td>{item.sent_at ? formatProjectDate(manilaDate(item.sent_at)) : "—"}</td>
                <td>{item.subject ?? item.title}</td>
                <td>{item.recipient_name ? `${item.recipient_name} (${item.recipient_username})` : item.recipient_username}</td>
                <td>{readLabel(item)}</td>
                <td>
                  <button type="button" className="pd-small-button" onClick={() => setOpen(open === item.id ? null : item.id)} aria-expanded={open === item.id}>
                    {open === item.id ? "Hide" : "View"}
                  </button>
                  {canEdit && (
                    <>
                      {" "}
                      <button type="button" className="pd-small-button" onClick={() => void remove(item)} disabled={busy}>Delete</button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown && (
        <>
          <pre className="pd-memo-text" aria-label={`Letter: ${shown.subject ?? shown.title}`}>{shown.letter ?? shown.body}</pre>
          <div className="pd-memo-actions">
            <DownloadButtons document={() => letterDocument(shown)} docxName={letterFileName(shown, "docx")} pdfName={letterFileName(shown, "pdf")} />
          </div>
        </>
      )}
    </>
  );
}
