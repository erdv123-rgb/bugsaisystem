"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import {
  batchLinks,
  buildLinkBody,
  checkAccomplishment,
  describeLink,
  initialDraft,
  lineKey,
  logbookLinksBatchUrl,
  logbookLinksUrl,
  logbookLinkUrl,
  NOT_ACTIVITY,
  parseLogbookLinks,
  suggestMatches,
} from "@/lib/progress";
import type { LineDraft, LinkableActivity, LogbookLine, LogbookLinks } from "@/lib/progress";
import "@/styles/dashboards/project-progress.css";

type Props = {
  projectId: string;
  initial: LogbookLinks;
  /** The project's site engineer may link and record accomplishment (the backend checks again). */
  canEdit: boolean;
};

const BATCH = "__batch";
const draftsFor = (links: LogbookLinks) =>
  Object.fromEntries(links.lines.map((line) => [lineKey(line), initialDraft(line, links.activities, links.glossary)]));

// Links each activity line of a VERIFIED logbook to a PERT-CPM activity, with that day's
// accomplishment. A line that clearly names an activity (its code, or most of its description) is
// pre-selected and marked "auto-matched"; weaker matches are only suggested. Nothing is saved
// until the site engineer saves a line with the day's accomplishment (the logbook form has no
// quantity), one at a time or with "Save all matched lines". The logbook itself never changes:
// links and accomplishment are stored separately.
export default function LogbookActivityLinks({ projectId, initial, canEdit }: Props) {
  const router = useRouter();
  const [links, setLinks] = useState(initial);
  const [drafts, setDrafts] = useState<Record<string, LineDraft>>(() => draftsFor(initial));
  const [busy, setBusy] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const byCode = new Map(links.activities.map((activity) => [activity.code, activity]));
  const linked = links.lines.filter((line) => line.link).length;
  const batch = batchLinks(links.lines, drafts, links.activities);

  const draftOf = (line: LogbookLine) => drafts[lineKey(line)] ?? initialDraft(line, links.activities, links.glossary);
  const setDraft = (line: LogbookLine, change: Partial<LineDraft>) => {
    // Choosing an activity by hand ends the automatic pre-selection.
    const auto = "choice" in change ? { auto: false } : {};
    setDrafts((current) => ({ ...current, [lineKey(line)]: { ...draftOf(line), ...change, ...auto } }));
    setProblems((current) => ({ ...current, [lineKey(line)]: "" }));
    setNotice("");
  };

  /** Sends a change; the saved lines take the backend's values, the other lines keep their drafts. */
  async function send(busyKey: string, savedKeys: string[], url: string, init: RequestInit, fallback: string): Promise<boolean> {
    setBusy(busyKey);
    setNotice("");
    const response = await requestJson<unknown>(url, init, fallback);
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) router.replace("/");
      else setProblems((current) => ({ ...current, [busyKey]: response.message }));
      return false;
    }
    const updated = parseLogbookLinks(response.data);
    if (!updated) {
      setProblems((current) => ({ ...current, [busyKey]: "The answer could not be read. Reload the page." }));
      return false;
    }
    setLinks(updated);
    setDrafts((current) => {
      const next = { ...current };
      for (const item of updated.lines) if (savedKeys.includes(lineKey(item))) next[lineKey(item)] = initialDraft(item, updated.activities, updated.glossary);
      return next;
    });
    router.refresh();
    return true;
  }

  function save(line: LogbookLine) {
    const key = lineKey(line);
    const draft = draftOf(line);
    if (!draft.choice) return setProblems((current) => ({ ...current, [key]: "Choose the PERT-CPM activity of this line, or mark it as not a PERT-CPM activity." }));
    let body;
    if (draft.choice === NOT_ACTIVITY) body = buildLinkBody(line, { kind: "not_activity" });
    else {
      const activity = byCode.get(draft.choice);
      if (!activity) return;
      const issue = checkAccomplishment(activity, draft.value, line.link);
      if (issue) return setProblems((current) => ({ ...current, [key]: issue }));
      body = buildLinkBody(line, { kind: "activity", activity, value: Number(draft.value) });
    }
    void send(key, [key], logbookLinksUrl(projectId, links.logbook_id), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, "The link could not be saved.");
  }

  async function saveAll() {
    if (batch.links.length === 0) return;
    const keys = batch.links.map((item) => lineKey(item));
    const left = batch.incomplete.length;
    const ok = await send(BATCH, keys, logbookLinksBatchUrl(projectId, links.logbook_id), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ links: batch.links }) }, "The lines could not be saved.");
    if (ok) {
      setNotice(`Saved ${keys.length} ${keys.length === 1 ? "line" : "lines"}.${left ? ` ${left} matched ${left === 1 ? "line still needs" : "lines still need"} the day's accomplishment.` : ""}`);
    }
  }

  function remove(line: LogbookLine) {
    if (!line.link || !window.confirm("Remove this link and its accomplishment? The line becomes \"not linked\"; the change is kept in the history.")) return;
    void send(lineKey(line), [lineKey(line)], logbookLinkUrl(projectId, links.logbook_id, line.link.id), { method: "DELETE" }, "The link could not be removed.");
  }

  const editing = canEdit && links.activities.length > 0;
  return (
    <section className="pd-card no-print" aria-label="Link to PERT-CPM">
      <h2>Link to PERT-CPM</h2>
      <p className="pd-card-sub">
        Each activity line of this verified logbook, linked to the contractor&apos;s PERT-CPM activity with that day&apos;s accomplishment.
        {canEdit
          ? " Lines that clearly name an activity are pre-selected (auto-matched); check them, enter the day's accomplishment and save. Other matches are only suggestions."
          : " Suggestions are only suggestions."}{" "}
        The logbook itself is not changed.
      </p>
      {links.activities.length === 0 && <p className="pd-card-empty">The manager has not entered the PERT-CPM activities yet, so lines cannot be linked.</p>}
      {links.lines.length === 0 ? (
        <p className="pd-card-empty">This logbook has no construction activity lines.</p>
      ) : (
        <>
          <p className="pd-card-note">{linked} of {links.lines.length} {links.lines.length === 1 ? "line" : "lines"} linked.</p>
          {editing && (
            <div className="pg-save-all">
              <button type="button" className="pd-small-button" onClick={saveAll} disabled={busy !== "" || batch.links.length === 0}>
                {busy === BATCH ? "Saving…" : `Save all matched lines (${batch.links.length})`}
              </button>
              <small>
                Saves every line that has an activity and that day&apos;s accomplishment, all together.
                {batch.incomplete.length > 0 && ` ${batch.incomplete.length} matched ${batch.incomplete.length === 1 ? "line needs" : "lines need"} the accomplishment first.`}
              </small>
              {problems[BATCH] && <p className="pd-location-error" role="alert">{problems[BATCH]}</p>}
              {notice && <p className="pd-card-note" role="status">{notice}</p>}
            </div>
          )}
          <ul className="pg-lines">
            {links.lines.map((line) => {
              const key = lineKey(line);
              const draft = draftOf(line);
              const activity = byCode.get(draft.choice);
              const suggestions = suggestMatches(line.text, links.activities, links.glossary);
              const autoMatched = editing && draft.auto && !line.link;
              return (
                <li key={key} className={`pg-line${line.link ? "" : " pg-unlinked"}`}>
                  <p className="pg-line-text"><span>{line.category}, line {line.line_index + 1}</span> {line.text}</p>
                  <p className="pg-line-state">
                    {line.link ? <strong>{describeLink(line.link)}</strong> : <strong>Not linked</strong>}
                    {autoMatched && <span className="pg-auto"> · auto-matched to {draft.choice}, not saved yet</span>}
                    {line.link?.activity_missing && <em> — activity no longer in the PERT-CPM (kept, not counted)</em>}
                    {line.link && <span> · by {line.link.updated_by}</span>}
                  </p>
                  {editing && (
                    <div className="pg-link-form">
                      {suggestions.length > 0 && !line.link && !autoMatched && (
                        <p className="pg-suggest">
                          Suggested:{" "}
                          {suggestions.map((item) => (
                            <button key={item.code} type="button" className="lb-confirm" onClick={() => setDraft(line, { choice: item.code })} title={item.reason}>
                              {item.code} ({item.reason})
                            </button>
                          ))}
                        </p>
                      )}
                      <label>
                        <span>PERT-CPM activity</span>
                        <select value={draft.choice} onChange={(event) => setDraft(line, { choice: event.target.value })} disabled={busy !== ""}>
                          <option value="">Choose…</option>
                          {links.activities.map((item) => <option key={item.code} value={item.code}>{item.code} — {item.description}</option>)}
                          <option value={NOT_ACTIVITY}>Not a PERT-CPM activity (e.g. housekeeping)</option>
                        </select>
                      </label>
                      {activity && (
                        <label>
                          <span>{activity.uses_quantity ? `Done that day (${activity.unit ?? "units"})` : "Done that day (% of the activity)"}</span>
                          <input inputMode="decimal" value={draft.value} onChange={(event) => setDraft(line, { value: event.target.value })} disabled={busy !== ""} />
                          <small>{recordedNote(activity)}</small>
                        </label>
                      )}
                      <div className="pg-link-actions">
                        <button type="button" className="pd-small-button" onClick={() => save(line)} disabled={busy !== ""}>{busy === key ? "Saving…" : line.link ? "Save correction" : "Save link"}</button>
                        {line.link && <button type="button" className="button-quiet" onClick={() => remove(line)} disabled={busy !== ""}>Remove</button>}
                      </div>
                    </div>
                  )}
                  {problems[key] && <p className="pd-location-error" role="alert">{problems[key]}</p>}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}

function recordedNote(activity: LinkableActivity): string {
  const recorded = Number(activity.recorded_percent.toFixed(2));
  if (activity.uses_quantity && activity.quantity) {
    const done = Number(((activity.recorded_percent / 100) * activity.quantity).toFixed(2));
    return `Recorded so far: ${done} of ${activity.quantity} ${activity.unit ?? "units"} (${recorded}%).`;
  }
  return `Recorded so far: ${recorded}% of the activity.`;
}
