"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { EMPTY_LETTER, LETTER_CATEGORIES, LETTER_CATEGORY_LABELS, projectLettersUrl, validateLetter } from "@/lib/dashboard-feeds";
import type { LetterForm, PertCpmRevision, ProjectLetter } from "@/lib/dashboard-feeds";
import { userLabel } from "@/lib/project-assignment";
import type { ProjectMember } from "@/lib/project-assignment";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-revisions.css";
import { manilaDate } from "@/lib/local-date";

type Props = {
  projectId: string;
  letters: ProjectLetter[];
  /** The project's contractor members (the backend checks the recipient again). */
  contractors: ProjectMember[];
  revisions: PertCpmRevision[];
  error?: string;
};

// Managers only: write a letter to a contractor of this project, for example about a
// construction plan change or a project concern. Sending it notifies only that contractor.
export default function ProjectLetters({ projectId, letters, contractors, revisions, error }: Props) {
  const router = useRouter();
  const [form, setForm] = useState<LetterForm>({ ...EMPTY_LETTER, recipient_id: contractors.length === 1 ? contractors[0].user_id : "" });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const update = (change: Partial<LetterForm>) => setForm((current) => ({ ...current, ...change }));

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const checked = validateLetter(form);
    if (!checked.ok) return setProblem(checked.message);
    setBusy(true);
    setProblem("");
    setMessage("");
    const response = await requestJson<ProjectLetter>(
      projectLettersUrl(projectId),
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(checked.payload) },
      "The letter could not be sent.",
    );
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setProblem(response.message);
      return;
    }
    setForm({ ...EMPTY_LETTER, recipient_id: form.recipient_id });
    setMessage(`Letter sent to ${response.data.recipient_username}. They are notified on their dashboard.`);
    router.refresh();
  }

  return (
    <section className="pd-card" aria-label="Letters to the contractor">
      <h2>Letters to the contractor</h2>
      <p className="pd-card-sub">Write to the project&apos;s contractor about construction plan changes or project concerns. Only the chosen contractor is notified.</p>
      {error && <p className="pd-card-empty">{error}</p>}

      {contractors.length === 0 ? (
        <p className="pd-card-empty">This project has no contractor member to write to.</p>
      ) : (
        <form className="pr-letter" onSubmit={send}>
          <label>To *
            <select value={form.recipient_id} onChange={(event) => update({ recipient_id: event.target.value })} disabled={busy}>
              <option value="">Choose a contractor</option>
              {contractors.map((member) => <option key={member.user_id} value={member.user_id}>{userLabel(member)}</option>)}
            </select>
          </label>
          <label>About *
            <select value={form.category} onChange={(event) => update({ category: event.target.value })} disabled={busy}>
              {LETTER_CATEGORIES.map((category) => <option key={category} value={category}>{LETTER_CATEGORY_LABELS[category]}</option>)}
            </select>
          </label>
          {revisions.length > 0 && (
            <label>PERT-CPM revision (optional)
              <select value={form.revision_id} onChange={(event) => update({ revision_id: event.target.value })} disabled={busy}>
                <option value="">None</option>
                {revisions.map((revision) => <option key={revision.id} value={revision.id}>Revision {revision.revision_number} ({revision.filename})</option>)}
              </select>
            </label>
          )}
          <label className="pr-wide">Subject *<input value={form.subject} onChange={(event) => update({ subject: event.target.value })} maxLength={200} disabled={busy} /></label>
          <label className="pr-wide">Letter *<textarea value={form.body} onChange={(event) => update({ body: event.target.value })} maxLength={5000} rows={5} disabled={busy} /></label>
          <div className="pr-wide"><button type="submit" className="pd-small-button" disabled={busy}>{busy ? "Sending…" : "Send letter"}</button></div>
        </form>
      )}
      {message && <p className="pd-card-note" role="status">{message}</p>}
      {problem && <p className="pd-location-error" role="alert">{problem}</p>}

      {letters.length > 0 && (
        <ul className="pr-list">
          {letters.map((letter) => (
            <li key={letter.id} className="pr-item">
              <p className="pr-meta">{formatProjectDate(manilaDate(letter.sent_at))} · to {letter.recipient_username}{letter.recipient_deleted ? " (account deleted)" : ""} · {LETTER_CATEGORY_LABELS[letter.category]} · {letter.recipient_deleted ? "—" : letter.read_at ? "Read" : "Unread"}{letter.revision_number !== null ? ` · revision ${letter.revision_number}` : ""}</p>
              <p><strong>{letter.subject}</strong></p>
              <p className="pr-text">{letter.body}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
