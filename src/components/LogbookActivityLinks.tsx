"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { buildLinkBody, checkAccomplishment, describeLink, logbookLinksUrl, logbookLinkUrl, parseLogbookLinks, suggestMatches } from "@/lib/progress";
import type { LinkableActivity, LogbookLine, LogbookLinks } from "@/lib/progress";
import "@/styles/dashboards/project-progress.css";

type Props = {
  projectId: string;
  initial: LogbookLinks;
  /** The project's site engineer may link and record accomplishment (the backend checks again). */
  canEdit: boolean;
};

const NOT_ACTIVITY = "__not_activity";
type Draft = { choice: string; value: string };

const draftOf = (line: LogbookLine): Draft => {
  const link = line.link;
  if (!link) return { choice: "", value: "" };
  if (link.link_type === "not_activity") return { choice: NOT_ACTIVITY, value: "" };
  return { choice: link.activity_code ?? "", value: String(link.quantity ?? link.percent ?? "") };
};
const keyOf = (line: Pick<LogbookLine, "category" | "line_index">) => `${line.category}#${line.line_index}`;

// Links each activity line of a VERIFIED logbook to a PERT-CPM activity, with that day's
// accomplishment. Matches are only suggested; the site engineer chooses and saves every link.
// The logbook itself never changes: links and accomplishment are stored separately.
export default function LogbookActivityLinks({ projectId, initial, canEdit }: Props) {
  const router = useRouter();
  const [links, setLinks] = useState(initial);
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() => Object.fromEntries(initial.lines.map((line) => [keyOf(line), draftOf(line)])));
  const [busy, setBusy] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const byCode = new Map(links.activities.map((activity) => [activity.code, activity]));
  const linked = links.lines.filter((line) => line.link).length;

  const setDraft = (line: LogbookLine, change: Partial<Draft>) => {
    setDrafts((current) => ({ ...current, [keyOf(line)]: { ...(current[keyOf(line)] ?? draftOf(line)), ...change } }));
    setProblems((current) => ({ ...current, [keyOf(line)]: "" }));
  };

  async function send(line: LogbookLine, url: string, init: RequestInit, fallback: string) {
    setBusy(keyOf(line));
    const response = await requestJson<unknown>(url, init, fallback);
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setProblems((current) => ({ ...current, [keyOf(line)]: response.message }));
    }
    const updated = parseLogbookLinks(response.data);
    if (!updated) return setProblems((current) => ({ ...current, [keyOf(line)]: "The answer could not be read. Reload the page." }));
    setLinks(updated);
    setDrafts((current) => {
      const next = { ...current };
      for (const item of updated.lines) if (keyOf(item) === keyOf(line)) next[keyOf(item)] = draftOf(item);
      return next;
    });
    router.refresh();
  }

  function save(line: LogbookLine) {
    const draft = drafts[keyOf(line)] ?? draftOf(line);
    if (!draft.choice) return setProblems((current) => ({ ...current, [keyOf(line)]: "Choose the PERT-CPM activity of this line, or mark it as not a PERT-CPM activity." }));
    let body;
    if (draft.choice === NOT_ACTIVITY) body = buildLinkBody(line, { kind: "not_activity" });
    else {
      const activity = byCode.get(draft.choice);
      if (!activity) return;
      const issue = checkAccomplishment(activity, draft.value, line.link);
      if (issue) return setProblems((current) => ({ ...current, [keyOf(line)]: issue }));
      body = buildLinkBody(line, { kind: "activity", activity, value: Number(draft.value) });
    }
    void send(line, logbookLinksUrl(projectId, links.logbook_id), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, "The link could not be saved.");
  }

  function remove(line: LogbookLine) {
    if (!line.link || !window.confirm("Remove this link and its accomplishment? The line becomes \"not linked\"; the change is kept in the history.")) return;
    void send(line, logbookLinkUrl(projectId, links.logbook_id, line.link.id), { method: "DELETE" }, "The link could not be removed.");
  }

  return (
    <section className="pd-card no-print" aria-label="Link to PERT-CPM">
      <h2>Link to PERT-CPM</h2>
      <p className="pd-card-sub">
        Each activity line of this verified logbook, linked to the contractor&apos;s PERT-CPM activity with that day&apos;s accomplishment. Suggestions are only
        suggestions{canEdit ? ": choose and save every link yourself" : ""}. The logbook itself is not changed.
      </p>
      {links.activities.length === 0 && <p className="pd-card-empty">The contractor has not entered the PERT-CPM activities yet, so lines cannot be linked.</p>}
      {links.lines.length === 0 ? (
        <p className="pd-card-empty">This logbook has no construction activity lines.</p>
      ) : (
        <>
          <p className="pd-card-note">{linked} of {links.lines.length} {links.lines.length === 1 ? "line" : "lines"} linked.</p>
          <ul className="pg-lines">
            {links.lines.map((line) => {
              const key = keyOf(line);
              const draft = drafts[key] ?? draftOf(line);
              const activity = byCode.get(draft.choice);
              const suggestions = suggestMatches(line.text, links.activities, links.glossary);
              return (
                <li key={key} className={`pg-line${line.link ? "" : " pg-unlinked"}`}>
                  <p className="pg-line-text"><span>{line.category}, line {line.line_index + 1}</span> {line.text}</p>
                  <p className="pg-line-state">
                    {line.link ? <strong>{describeLink(line.link)}</strong> : <strong>Not linked</strong>}
                    {line.link?.activity_missing && <em> — activity no longer in the PERT-CPM (kept, not counted)</em>}
                    {line.link && <span> · by {line.link.updated_by}</span>}
                  </p>
                  {canEdit && links.activities.length > 0 && (
                    <div className="pg-link-form">
                      {suggestions.length > 0 && !line.link && (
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
