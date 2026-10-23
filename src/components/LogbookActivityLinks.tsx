"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import {
  buildLinkBody,
  formatConfidence,
  initialChoice,
  lineBody,
  lineKey,
  lineState,
  logbookLinksBatchUrl,
  logbookLinksUrl,
  logbookLinkUrl,
  logbookMatchesUrl,
  logbookRejectUrl,
  MATCH_LINES_ANCHOR,
  NOT_ACTIVITY,
  parseLogbookLinks,
  proposedBatch,
} from "@/lib/progress";
import type { LogbookLine, LogbookLinks } from "@/lib/progress";
import "@/styles/dashboards/project-progress.css";

type Props = {
  projectId: string;
  initial: LogbookLinks;
  /** The project's site engineer may approve, change and reject matches (the backend checks again). */
  canEdit: boolean;
};

const BATCH = "__batch";
const MATCHING = "__matching";
const choicesFor = (links: LogbookLinks) => Object.fromEntries(links.lines.map((line) => [lineKey(line), initialChoice(line)]));
const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// The activity lines of a VERIFIED logbook, each with the AI's match to a PERT-CPM activity
// (Gemini, run when the logbook was verified). A match is only a proposal: the site engineer
// approves it, chooses another activity, rejects it, or marks the line as not a PERT-CPM
// activity. Only an approved match counts: the logbook date becomes a work day of the activity.
// Nothing is typed in, and the logbook itself never changes.
export default function LogbookActivityLinks({ projectId, initial, canEdit }: Props) {
  const router = useRouter();
  const [links, setLinks] = useState(initial);
  const [choices, setChoices] = useState<Record<string, string>>(() => choicesFor(initial));
  const [completions, setCompletions] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const byCode = new Map(links.activities.map((activity) => [activity.code, activity]));
  const approved = links.lines.filter((line) => line.link).length;
  const batch = proposedBatch(links.lines);
  const editing = canEdit && links.activities.length > 0;

  const choiceOf = (line: LogbookLine) => choices[lineKey(line)] ?? initialChoice(line);
  const completedOf = (line: LogbookLine) => completions[lineKey(line)] ?? (line.link?.completed ?? line.match?.status_hint === "completed");
  const clearProblem = (key: string) => setProblems((current) => ({ ...current, [key]: "" }));

  /** Sends a change; the changed lines take the backend's values, the other lines keep their choices. */
  async function send(busyKey: string, changedKeys: string[] | "all", url: string, init: RequestInit, fallback: string): Promise<boolean> {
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
    setChoices((current) => {
      const next = { ...current };
      for (const item of updated.lines) if (changedKeys === "all" || changedKeys.includes(lineKey(item))) next[lineKey(item)] = initialChoice(item);
      return next;
    });
    setCompletions((current) => {
      const next = { ...current };
      for (const item of updated.lines) if (changedKeys === "all" || changedKeys.includes(lineKey(item))) delete next[lineKey(item)];
      return next;
    });
    router.refresh();
    return true;
  }

  function approve(line: LogbookLine) {
    const key = lineKey(line);
    const choice = choiceOf(line);
    if (!choice) return setProblems((current) => ({ ...current, [key]: "Choose the PERT-CPM activity of this line, or mark it as not a PERT-CPM activity." }));
    const body = choice === NOT_ACTIVITY
      ? buildLinkBody(line, { kind: "not_activity" })
      : buildLinkBody(line, { kind: "activity", code: choice, completed: line.states_completion && completedOf(line) });
    void send(key, [key], logbookLinksUrl(projectId, links.logbook_id), json("PUT", body), "The line could not be saved.");
  }

  async function approveAll() {
    if (batch.length === 0) return;
    const ok = await send(BATCH, batch.map((item) => lineKey(item)), logbookLinksBatchUrl(projectId, links.logbook_id), json("PUT", { links: batch }), "The lines could not be approved.");
    if (ok) setNotice(`Approved ${batch.length} proposed ${batch.length === 1 ? "line" : "lines"}.`);
  }

  function reject(line: LogbookLine) {
    const key = lineKey(line);
    void send(key, [key], logbookRejectUrl(projectId, links.logbook_id), json("POST", lineBody(line)), "The match could not be rejected.");
  }

  function undo(line: LogbookLine) {
    if (!line.link || !window.confirm("Undo this approval? The line no longer counts as a work day; the change is kept in the history.")) return;
    void send(lineKey(line), [lineKey(line)], logbookLinkUrl(projectId, links.logbook_id, line.link.id), { method: "DELETE" }, "The approval could not be undone.");
  }

  async function matchLines() {
    const ok = await send(MATCHING, "all", logbookMatchesUrl(projectId, links.logbook_id), { method: "POST" }, "The AI matching is unavailable right now.");
    if (ok) setNotice("The lines were matched again. Lines already decided on were not changed.");
  }

  return (
    <section id={MATCH_LINES_ANCHOR} className="pd-card no-print" aria-label="Match to PERT-CPM">
      <h2>Match to PERT-CPM</h2>
      <p className="pd-card-sub">
        Each activity line of this verified logbook, matched by the AI to an activity of the PERT-CPM. A match is only a proposal until it is
        approved; each approved line makes this date a work day of its activity (actual progress is estimated from the work days). Proposals at
        {" "}{formatConfidence(links.match_threshold)} confidence or more are marked &quot;proposed&quot;, lower ones &quot;needs review&quot;. The logbook itself is not changed.
      </p>
      {links.activities.length === 0 && <p className="pd-card-empty">The manager has not imported the PERT-CPM schedule yet, so lines cannot be matched.</p>}
      {links.lines.length === 0 ? (
        <p className="pd-card-empty">This logbook has no construction activity lines.</p>
      ) : (
        <>
          <p className="pd-card-note">{approved} of {links.lines.length} {links.lines.length === 1 ? "line" : "lines"} decided.</p>
          {editing && (
            <div className="pg-save-all">
              {!links.matched && (
                <button type="button" className="pd-small-button" onClick={matchLines} disabled={busy !== ""}>
                  {busy === MATCHING ? "Matching…" : "Match lines"}
                </button>
              )}
              <button type="button" className="pd-small-button" onClick={approveAll} disabled={busy !== "" || batch.length === 0}>
                {busy === BATCH ? "Approving…" : `Approve all proposed (${batch.length})`}
              </button>
              {links.matched && (
                <button type="button" className="button-quiet" onClick={matchLines} disabled={busy !== ""}>{busy === MATCHING ? "Matching…" : "Match again"}</button>
              )}
              <small>
                {links.matched
                  ? "Approve all proposed approves only the proposed matches; check the others line by line. A completion is approved on its own line."
                  : "These lines have not been matched by the AI yet (it was unavailable when the logbook was verified, or the logbook is older). Match them, or choose each activity yourself."}
              </small>
              {(problems[BATCH] || problems[MATCHING]) && <p className="pd-location-error" role="alert">{problems[BATCH] || problems[MATCHING]}</p>}
              {notice && <p className="pd-card-note" role="status">{notice}</p>}
            </div>
          )}
          <ul className="pg-lines">
            {links.lines.map((line) => {
              const key = lineKey(line);
              const choice = choiceOf(line);
              const match = line.match;
              const pending = !line.link && match?.decision === "pending";
              return (
                <li key={key} className={`pg-line${line.link ? "" : " pg-unlinked"}`}>
                  <p className="pg-line-text"><span>{line.category}, line {line.line_index + 1}</span> {line.text}</p>
                  <p className="pg-line-state">
                    <strong>{lineState(line)}</strong>
                    {line.link?.activity_missing && <em> — activity no longer in the PERT-CPM (kept, not counted)</em>}
                    {line.link && <span> · by {line.link.updated_by}</span>}
                  </p>
                  {match && (
                    <p className="pg-match">
                      <span>AI {match.activity_code ? `proposed ${match.activity_code}${byCode.get(match.activity_code) ? ` (${byCode.get(match.activity_code)?.description})` : ""}` : "found no activity"}:</span>{" "}
                      {match.reason}
                      {match.status_hint && <span> The line says: {match.status_hint}.</span>}
                    </p>
                  )}
                  {editing && (
                    <div className="pg-link-form">
                      <label>
                        <span>PERT-CPM activity</span>
                        <select value={choice} onChange={(event) => { setChoices((current) => ({ ...current, [key]: event.target.value })); clearProblem(key); }} disabled={busy !== ""}>
                          <option value="">Choose…</option>
                          {links.activities.map((item) => <option key={item.code} value={item.code}>{item.code} — {item.description}</option>)}
                          <option value={NOT_ACTIVITY}>Not a PERT-CPM activity (e.g. housekeeping)</option>
                        </select>
                      </label>
                      {line.states_completion && choice !== "" && choice !== NOT_ACTIVITY && (
                        <label className="pg-check">
                          <input type="checkbox" checked={completedOf(line)} onChange={(event) => setCompletions((current) => ({ ...current, [key]: event.target.checked }))} disabled={busy !== ""} />
                          <span>The line says the activity was completed: count it as 100% from this date</span>
                        </label>
                      )}
                      <div className="pg-link-actions">
                        <button type="button" className="pd-small-button" onClick={() => approve(line)} disabled={busy !== ""}>
                          {busy === key ? "Saving…" : line.link ? "Save change" : match?.activity_code && choice === match.activity_code ? "Approve" : "Save"}
                        </button>
                        {(pending || line.link) && match && <button type="button" className="button-quiet" onClick={() => reject(line)} disabled={busy !== ""}>Reject</button>}
                        {line.link && <button type="button" className="button-quiet" onClick={() => undo(line)} disabled={busy !== ""}>Undo</button>}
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
