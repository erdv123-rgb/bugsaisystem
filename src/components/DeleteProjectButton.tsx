"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { afterDeletionPath, confirmsDeletion, deletionLines, deletionSummaryUrl, parseDeletionSummary, projectUrl } from "@/lib/project-deletion";
import type { DeletionSummary } from "@/lib/project-deletion";
import "@/styles/dashboards/project-deletion.css";

type Props = {
  projectId: string;
  projectCode: string;
  projectName: string;
  /** The opening button's text and class (the project sidebar shows "Delete project…" as a menu item). */
  label?: string;
  className?: string;
};

// "Delete project" for managers: a confirmation dialog lists everything that will be removed
// and enables Delete only when the exact project code is typed. The backend allows only
// managers and deletes everything in one transaction; afterwards the manager is sent to the
// project list with "Project <code> was deleted."
export default function DeleteProjectButton({ projectId, projectCode, projectName, label = "Delete project", className = "pdel-button" }: Props) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const [summary, setSummary] = useState<DeletionSummary | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState<"" | "loading" | "deleting">("");
  const [problem, setProblem] = useState("");
  const ready = summary !== null && confirmsDeletion(typed, projectCode);

  async function open() {
    setTyped("");
    setProblem("");
    setSummary(null);
    dialog.current?.showModal();
    setBusy("loading");
    const response = await requestJson<unknown>(deletionSummaryUrl(projectId), undefined, "What would be deleted could not be loaded.");
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    const parsed = parseDeletionSummary(response.data);
    if (!parsed) return setProblem("What would be deleted could not be read. Please try again.");
    setSummary(parsed);
  }

  async function remove() {
    if (!ready) return;
    setBusy("deleting");
    setProblem("");
    const response = await requestJson<unknown>(projectUrl(projectId), { method: "DELETE" }, "The project could not be deleted.");
    if (!response.ok) {
      setBusy("");
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    dialog.current?.close();
    router.push(afterDeletionPath(projectCode));
    router.refresh();
  }

  return (
    <>
      <button type="button" className={className} onClick={open}>{label}</button>
      <dialog ref={dialog} className="pdel-dialog" aria-labelledby={`pdel-title-${projectId}`} onClose={() => setBusy((current) => (current === "deleting" ? current : ""))}>
        <h2 id={`pdel-title-${projectId}`}>Delete {projectName} ({projectCode})?</h2>
        <p>This permanently removes the project and everything recorded for it. It cannot be undone.</p>
        {busy === "loading" && <p role="status">Counting what will be removed…</p>}
        {summary && (
          <>
            <p className="pdel-lead">The following will be removed:</p>
            <ul className="pdel-list">
              {deletionLines(summary.counts).map((line) => <li key={line}>{line}</li>)}
            </ul>
            <p>The stored PERT-CPM and logbook files are deleted too. User accounts are not deleted.</p>
            <label className="pdel-confirm">
              <span>Type the project code <strong>{projectCode}</strong> to confirm</span>
              <input value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" spellCheck={false} disabled={busy === "deleting"} />
            </label>
          </>
        )}
        {problem && <p className="pd-location-error" role="alert">{problem}</p>}
        <div className="pdel-actions">
          <button type="button" className="button-quiet" onClick={() => dialog.current?.close()} disabled={busy === "deleting"}>Cancel</button>
          <button type="button" className="pdel-delete" onClick={remove} disabled={!ready || busy !== ""}>
            {busy === "deleting" ? "Deleting…" : "Delete project"}
          </button>
        </div>
      </dialog>
    </>
  );
}
