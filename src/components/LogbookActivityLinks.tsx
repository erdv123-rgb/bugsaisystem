"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import {
  buildLinkBody,
  initialChoice,
  lineBody,
  lineKey,
  LINE_MATCH_FAILED,
  lineState,
  logbookLinksBatchUrl,
  logbookLinksUrl,
  logbookLinkUrl,
  logbookMatchesUrl,
  logbookRejectUrl,
  MATCH_LINES_ANCHOR,
  MATCHING_POLL_MS,
  matchingView,
  parseLogbookLinks,
  proposedBatch,
  quantityInput,
  quantityLabel,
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
const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// The activity lines of a VERIFIED logbook, each with the AI's match to a PERT-CPM activity
// (Gemini, run in the background after the logbook was verified; while it runs, the lines are
// read again every few seconds). A match is only a proposal: the site engineer
// approves it, chooses another activity, or rejects it (also for a line that is not PERT-CPM
// work, e.g. housekeeping). Only an approved match counts: the logbook date becomes a work day of the activity.
// With it the site engineer enters the quantity done that day (in the activity's PERT-CPM unit):
// the SWA then counts the measured quantity; left blank, the work day is an estimate. The logbook
// itself never changes.
export default function LogbookActivityLinks({ projectId, initial, canEdit }: Props) {
  const router = useRouter();
  const [links, setLinks] = useState(initial);
  // Only the choices the site engineer changed: the other lines follow their link or the AI's
  // proposal, also when new proposals arrive while they work.
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [completions, setCompletions] = useState<Record<string, boolean>>({});
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const byCode = new Map(links.activities.map((activity) => [activity.code, activity]));
  const batch = proposedBatch(links.lines);
  const editing = canEdit && links.activities.length > 0;
  const matching = matchingView(links);

  // While the matching runs: read the lines again (GET only; nothing is saved here).
  useEffect(() => {
    if (!matching.running) return;
    const timer = window.setInterval(async () => {
      const response = await requestJson<unknown>(logbookLinksUrl(projectId, links.logbook_id), { cache: "no-store" }, "The lines could not be loaded.");
      if (!response.ok) {
        if (response.status === 401) router.replace("/");
        return; // tried again at the next tick
      }
      const updated = parseLogbookLinks(response.data);
      if (updated) setLinks(updated);
    }, MATCHING_POLL_MS);
    return () => window.clearInterval(timer);
  }, [matching.running, projectId, links.logbook_id, router]);

  const choiceOf = (line: LogbookLine) => choices[lineKey(line)] ?? initialChoice(line);
  const quantityOf = (line: LogbookLine) => quantities[lineKey(line)] ?? (line.link?.quantity !== null && line.link?.quantity !== undefined ? String(line.link.quantity) : "");
  const completedOf = (line: LogbookLine) => completions[lineKey(line)] ?? (line.link?.completed ?? line.match?.status_hint === "completed");
  const clearProblem = (key: string) => setProblems((current) => ({ ...current, [key]: "" }));

  /** Sends a change; the changed lines take the backend's values, the other lines keep their choices. */
  async function send(busyKey: string, changedKeys: string[], url: string, init: RequestInit, fallback: string): Promise<boolean> {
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
    const reset = (current: Record<string, unknown>) => Object.fromEntries(Object.entries(current).filter(([key]) => !changedKeys.includes(key)));
    setChoices((current) => reset(current) as Record<string, string>);
    setCompletions((current) => reset(current) as Record<string, boolean>);
    setQuantities((current) => reset(current) as Record<string, string>);
    router.refresh();
    return true;
  }

  function approve(line: LogbookLine) {
    const key = lineKey(line);
    const choice = choiceOf(line);
    if (!choice) return setProblems((current) => ({ ...current, [key]: "Choose the PERT-CPM activity of this line, or reject the match." }));
    const quantity = quantityInput(quantityOf(line));
    if (!quantity.ok) return setProblems((current) => ({ ...current, [key]: quantity.message }));
    const body = buildLinkBody(line, { code: choice, completed: line.states_completion && completedOf(line), quantity: quantity.value });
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

  /** Starts the matching in the background (the backend answers at once); the choices already
   *  made are kept, and lines already decided on are not changed. */
  function matchLines() {
    void send(MATCHING, [], logbookMatchesUrl(projectId, links.logbook_id), { method: "POST" }, "The matching service could not be started.");
  }

  return (
    <section id={MATCH_LINES_ANCHOR} className="pd-card no-print" aria-label="Activity Matching">
      <h2>Activity Matching</h2>
      {links.activities.length === 0 && <p className="pd-card-empty">The manager has not imported the PERT-CPM schedule yet, so lines cannot be matched.</p>}
      {links.lines.length === 0 ? (
        <p className="pd-card-empty">This logbook has no construction activity lines.</p>
      ) : (
        <>
          {matching.message && <p className="pd-card-note" role="status">{matching.message}</p>}
          {editing && (
            <div className="pg-save-all">
              {!links.matched && (
                <button type="button" className="pd-small-button" onClick={matchLines} disabled={busy !== "" || matching.running}>
                  {busy === MATCHING || matching.running ? "Matching…" : matching.button}
                </button>
              )}
              <button type="button" className="pd-small-button" onClick={approveAll} disabled={busy !== "" || batch.length === 0}>
                {busy === BATCH ? "Approving…" : `Approve all proposed (${batch.length})`}
              </button>
              {links.matched && (
                <button type="button" className="button-quiet" onClick={matchLines} disabled={busy !== "" || matching.running}>
                  {busy === MATCHING || matching.running ? "Matching…" : "Match again"}
                </button>
              )}
              <small>
                {links.matched
                  ? "Approve all proposed approves only the proposed matches; check the others line by line. A completion is approved on its own line."
                  : matching.running
                    ? "You can choose each line's activity yourself while the service works."
                    : "These lines have not been matched by the service yet (it failed, or the logbook is older). Match them, or choose each activity yourself."}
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
                    {line.link && <span> · {quantityLabel(line.link)} · by {line.link.updated_by}</span>}
                  </p>
                  {match && (
                    <p className="pg-match">
                      <span>Service {match.activity_code ? `proposed ${match.activity_code}${byCode.get(match.activity_code) ? ` (${byCode.get(match.activity_code)?.description})` : ""}` : "found no activity"}:</span>{" "}
                      {match.reason}
                      {match.status_hint && <span> The line says: {match.status_hint}.</span>}
                    </p>
                  )}
                  {line.match_failed && !line.link && <p className="pd-location-error">{LINE_MATCH_FAILED}</p>}
                  {editing && (
                    <div className="pg-link-form">
                      <label>
                        <span>PERT-CPM activity</span>
                        <select value={choice} onChange={(event) => { setChoices((current) => ({ ...current, [key]: event.target.value })); clearProblem(key); }} disabled={busy !== ""}>
                          <option value="">Choose…</option>
                          {links.activities.map((item) => <option key={item.code} value={item.code}>{item.code} — {item.description}</option>)}
                        </select>
                      </label>
                      {choice !== "" && (
                        <label className="pg-quantity">
                          <span>Quantity done this day{byCode.get(choice)?.unit ? ` (${byCode.get(choice)?.unit})` : ""}</span>
                          <input
                            inputMode="decimal"
                            value={quantityOf(line)}
                            onChange={(event) => { setQuantities((current) => ({ ...current, [key]: event.target.value })); clearProblem(key); }}
                            placeholder={byCode.get(choice)?.quantity ? `of ${byCode.get(choice)?.quantity?.toLocaleString("en-US")} in the PERT-CPM` : "no PERT-CPM quantity"}
                            disabled={busy !== "" || !byCode.get(choice)?.quantity}
                          />
                          <small>Measured on site; leave blank to count the day as an estimate.</small>
                        </label>
                      )}
                      {line.states_completion && choice !== "" && (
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
