"use client";

import { useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { isMemorandum, LETTER_CATEGORY_LABELS, letterParts, notificationReadUrl, PROGRESS_NOTICE_TITLES } from "@/lib/dashboard-feeds";
import type { ContractorNotification, NotificationLetter } from "@/lib/dashboard-feeds";
import { formatProjectDate } from "@/lib/project-home";
import { letterDocument, letterFileName, sentMemorandum } from "@/lib/letter-export";
import LetterPdfView from "./LetterPdfView";
import "@/styles/dashboards/project-detail.css";
import "@/styles/dashboards/main-dashboard.css";
import { manilaDate } from "@/lib/local-date";

// The contractor's Notifications (contractor dashboard only; the backend returns only the
// signed-in contractor's own): letters a manager sent them, notices when one of their
// projects' progress status changes (far ahead, ahead, behind, critical), and confirmed plan
// changes (a PERT-CPM revision confirmed as significant). Opening one marks it as read. A
// memorandum (Daily Memo, Catch-up Plan) opens in a reading view: the header, then the letter.
export default function ContractorNotifications({ initial, error }: { initial: ContractorNotification[]; error?: string }) {
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [problem, setProblem] = useState("");
  const unread = items.filter((item) => !item.read).length;

  async function markRead(item: ContractorNotification) {
    if (item.read) return;
    const response = await requestJson<ContractorNotification>(notificationReadUrl(item.id), { method: "POST" }, "The notification could not be marked as read.");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setProblem(response.message);
      return;
    }
    setItems((current) => current.map((entry) => (entry.id === item.id ? { ...entry, read: true, read_at: response.data.read_at } : entry)));
  }

  return (
    <section className="pd-card md-feed" aria-label="Notifications">
      <div className="pd-card-head">
        <h2>Notifications</h2>
        {unread > 0 && <span className="md-badge">{unread} unread</span>}
      </div>
      <p className="pd-card-sub">Letters from the manager about your projects, notices when a project&apos;s progress moves ahead of or behind schedule, and confirmed changes to the PERT-CPM.</p>
      {error ? (
        <p className="pd-card-empty">{error}</p>
      ) : items.length === 0 ? (
        <p className="pd-card-empty">No notifications yet.</p>
      ) : (
        <ul className="md-feed-list">
          {items.map((item) => item.letter && isMemorandum(item.letter.category) ? (
            <li key={item.id} className={`md-feed-item${item.read ? "" : " md-unread"}`}>
              <MemorandumLetter item={item} letter={item.letter} onOpen={() => void markRead(item)} />
            </li>
          ) : (
            <li key={item.id} className={`md-feed-item${item.read ? "" : " md-unread"}`}>
              <details onToggle={(event) => (event.currentTarget.open ? void markRead(item) : undefined)}>
                {item.letter ? (
                  <>
                    <summary>
                      <span className="md-feed-meta">
                        {item.read ? "Read" : "Unread"} · {LETTER_CATEGORY_LABELS[item.letter.category]} · {formatProjectDate(manilaDate(item.letter.sent_at))}
                      </span>
                      <span className="md-feed-title"><strong>{item.letter.subject}</strong></span>
                      <span className="md-feed-project">{item.letter.project_name} ({item.letter.project_code}) · from {item.letter.sender}</span>
                    </summary>
                    <div className="md-letter">
                      {item.letter.revision_number !== null && <p className="pd-card-note">About PERT-CPM revision {item.letter.revision_number}.</p>}
                      <p className="md-letter-body">{item.letter.body}</p>
                      <p className="pd-card-note"><Link href={`/dashboard/projects/${item.letter.project_id}`}>Open the project</Link></p>
                    </div>
                  </>
                ) : item.progress ? (
                  <>
                    <summary>
                      <span className="md-feed-meta">
                        {item.read ? "Read" : "Unread"} · Progress · {formatProjectDate(manilaDate(item.created_at))}
                      </span>
                      <span className="md-feed-title"><strong>{PROGRESS_NOTICE_TITLES[item.progress.status]}</strong></span>
                      <span className="md-feed-project">{item.progress.project_name} ({item.progress.project_code}) · from the progress tracking</span>
                    </summary>
                    <div className="md-letter">
                      <p className="md-letter-body">{item.progress.message}</p>
                      <p className="pd-card-note"><Link href={`/dashboard/projects/${item.progress.project_id}?section=progress`}>Open the project&apos;s progress</Link></p>
                    </div>
                  </>
                ) : item.plan_change ? (
                  <>
                    <summary>
                      <span className="md-feed-meta">
                        {item.read ? "Read" : "Unread"} · Plan change · {formatProjectDate(manilaDate(item.created_at))}
                      </span>
                      <span className="md-feed-title"><strong>PERT-CPM revision {item.plan_change.revision_number} confirmed</strong></span>
                      <span className="md-feed-project">
                        {item.plan_change.project_name} ({item.plan_change.project_code}){item.plan_change.reviewed_by ? ` · confirmed by ${item.plan_change.reviewed_by}` : ""}
                      </span>
                    </summary>
                    <div className="md-letter">
                      <p className="md-letter-body">{item.plan_change.message}</p>
                      <p className="pd-card-note"><Link href={`/dashboard/projects/${item.plan_change.project_id}?section=revisions`}>Open the project&apos;s PERT-CPM and revisions</Link></p>
                    </div>
                  </>
                ) : null}
              </details>
            </li>
          ))}
        </ul>
      )}
      {problem && <p className="pd-location-error" role="alert">{problem}</p>}
    </section>
  );
}

// A memorandum in the list, and its reading view: a dialog with the letter as its document (the same
// PDF the manager downloads: the office letterhead on every page, "Page X of Y" at the bottom) and
// Download PDF / DOCX; the plain text stays below for phones that cannot show a PDF in the page.
// Opening it marks it as read.
function MemorandumLetter({ item, letter, onOpen }: { item: ContractorNotification; letter: NotificationLetter; onOpen: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const parts = letterParts(letter.body);
  const memo = useMemo(() => sentMemorandum(letter), [letter]);
  const model = useMemo(() => letterDocument(memo), [memo]);
  return (
    <>
      <button
        type="button"
        className="md-feed-open"
        onClick={() => {
          setOpen(true);
          dialog.current?.showModal();
          onOpen();
        }}
      >
        <span className="md-feed-meta">
          {item.read ? "Read" : "Unread"} · {LETTER_CATEGORY_LABELS[letter.category]} · {formatProjectDate(manilaDate(letter.sent_at))}
        </span>
        <span className="md-feed-title"><strong>{letter.subject}</strong></span>
        <span className="md-feed-project">{letter.project_name} ({letter.project_code}) · from {letter.sender} · Read the letter</span>
      </button>
      <dialog ref={dialog} className="md-reader md-reader--document" aria-label={letter.subject} onClose={() => setOpen(false)}>
        <div className="md-reader-head">
          <p className="md-reader-title">{parts.title || LETTER_CATEGORY_LABELS[letter.category]}</p>
          <button type="button" className="pd-small-button" onClick={() => dialog.current?.close()}>Close</button>
        </div>
        {open && (
          <LetterPdfView model={model} docxName={letterFileName(memo, "docx")} pdfName={letterFileName(memo, "pdf")} fallback={(
            <>
              {parts.fields.length > 0 && (
                <dl className="md-reader-fields">
                  {parts.fields.map((field) => (
                    <div key={field.label}><dt>{field.label}</dt><dd>{field.value}</dd></div>
                  ))}
                </dl>
              )}
              <pre className="md-reader-text">{parts.text}</pre>
            </>
          )} />
        )}
        <p className="pd-card-note"><Link href={`/dashboard/projects/${letter.project_id}`}>Open the project</Link></p>
      </dialog>
    </>
  );
}
