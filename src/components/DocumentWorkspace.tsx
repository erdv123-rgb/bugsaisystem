"use client";

import { useCallback, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import type { DocumentSummary, InsightGroup } from "@/lib/types";
import StatGrid from "./StatGrid";

type QueryResult = {
  answer: string;
  contexts: string[];
};

type IngestResult = {
  file_id: string;
  filename: string;
  chunks_stored: number;
};

// Matches the backend's default ALLOWED_FILE_TYPES. This only filters the file picker;
// the backend always validates the file itself.
const ACCEPTED_FILE_TYPES = ".pdf,.docx,.doc,.txt,.pptx,.xlsx,.csv,.jpg,.jpeg,.png";

type Props = {
  initialDocuments: DocumentSummary[];
  /** Role-specific question shortcuts, answered from the user's own documents. */
  insightGroups?: InsightGroup[];
  /** Show "documents / latest upload" numbers above the workspace. */
  showStats?: boolean;
  documentsHeading?: string;
  queryHeading?: string;
  queryDescription?: string;
};

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

// The document workspace from the original page (index a document, ask a question,
// grounded answer), plus the user's own document list. Every request goes through the
// Next.js API routes, and the backend enforces the role and document ownership.
export default function DocumentWorkspace({
  initialDocuments,
  insightGroups = [],
  showStats = true,
  documentsHeading = "Project documents",
  queryHeading = "Ask a question",
  queryDescription = "Answers stay scoped to the documents you have indexed.",
}: Props) {
  const router = useRouter();
  const questionRef = useRef<HTMLTextAreaElement>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>(initialDocuments);
  const [selectedFileId, setSelectedFileId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<QueryResult | null>(null);
  const [uploadStatus, setUploadStatus] = useState("");
  const [queryStatus, setQueryStatus] = useState("");
  const [documentsStatus, setDocumentsStatus] = useState("");
  const [busy, setBusy] = useState<"upload" | "query" | "delete" | null>(null);

  // 401: the session ended. 403: the role changed (the server sends the user to the
  // right dashboard, or the pending page, on refresh).
  const handleAuthFailure = useCallback((status: number) => {
    if (status === 401) {
      window.location.assign("/");
      return true;
    }
    if (status === 403) {
      router.refresh();
      return true;
    }
    return false;
  }, [router]);

  const loadDocuments = useCallback(async () => {
    const response = await requestJson<DocumentSummary[]>("/api/documents", undefined, "Could not load your documents.");
    if (response.ok) setDocuments(response.data);
    else if (!handleAuthFailure(response.status)) setDocumentsStatus(response.message);
  }, [handleAuthFailure]);

  async function ingest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!file) {
      setUploadStatus("Choose a document to upload.");
      return;
    }

    setBusy("upload");
    setUploadStatus("");
    setResult(null);
    const body = new FormData();
    body.append("file", file);

    const response = await requestJson<IngestResult>("/api/documents/ingest", { method: "POST", body }, "Upload failed.");
    setBusy(null);
    if (!response.ok) {
      if (!handleAuthFailure(response.status)) setUploadStatus(response.message);
      return;
    }

    setUploadStatus(`Indexed ${response.data.filename} (${response.data.chunks_stored} chunks).`);
    setFile(null);
    form.reset();
    setQueryStatus("");
    setSelectedFileId(response.data.file_id);
    await loadDocuments();
  }

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!query.trim()) {
      setQueryStatus("Enter a question.");
      return;
    }
    if (documents.length === 0) {
      setResult(null);
      setQueryStatus("No documents have been uploaded yet. Index a document first.");
      return;
    }

    setBusy("query");
    setQueryStatus("");
    setResult(null);
    const payload = selectedFileId ? { query, file_id: selectedFileId } : { query };
    const response = await requestJson<QueryResult>(
      "/api/query",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) },
      "Query failed.",
    );
    setBusy(null);
    if (!response.ok) {
      if (handleAuthFailure(response.status)) return;
      setQueryStatus(response.message);
      if (response.status === 404) {
        setSelectedFileId("");
        await loadDocuments();
      }
      return;
    }
    setResult(response.data);
  }

  async function removeDocument(document: DocumentSummary) {
    if (!window.confirm(`Delete "${document.filename}"? It will be removed from search and answers.`)) return;
    setBusy("delete");
    setDocumentsStatus("");
    const response = await requestJson<{ deleted: string }>(`/api/documents/${encodeURIComponent(document.file_id)}`, { method: "DELETE" }, "Could not delete the document.");
    setBusy(null);
    if (!response.ok) {
      if (!handleAuthFailure(response.status)) setDocumentsStatus(response.message);
      return;
    }
    if (selectedFileId === document.file_id) setSelectedFileId("");
    setResult(null);
    setDocumentsStatus(`Deleted ${document.filename}.`);
    await loadDocuments();
  }

  function applyQuestion(question: string) {
    setQuery(question);
    setResult(null);
    setQueryStatus("");
    questionRef.current?.focus();
    questionRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  return (
    <>
      {showStats && (
        <StatGrid
          label="Document overview"
          stats={[
            { label: "My documents", value: documents.length },
            { label: "Latest upload", value: documents.length ? formatDate(documents[0].upload_date) : "—" },
          ]}
        />
      )}

      {insightGroups.length > 0 && (
        <section className="section insight-grid" aria-label="Document insights">
          {insightGroups.map((group) => (
            <div className="panel" key={group.title}>
              <div><h2>{group.title}</h2><p>{group.description}</p></div>
              <ul className="insights">
                {group.questions.map((question) => (
                  <li key={question}><button type="button" className="insight-button" onClick={() => applyQuestion(question)}>{question}</button></li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}

      <section className="workspace" aria-label="Document workspace">
        <div className="panel">
          <div className="panel-heading">
            <span className="step">01</span>
            <div><h2>Index a document</h2><p>Add a source file to your workspace.</p></div>
          </div>
          <form onSubmit={ingest} className="form-stack">
            <label>Document<input type="file" accept={ACCEPTED_FILE_TYPES} onChange={(event) => setFile(event.target.files?.[0] ?? null)} /></label>
            <button type="submit" disabled={busy !== null}>{busy === "upload" ? "Indexing..." : "Index document"}</button>
          </form>
          {uploadStatus && <p className="status" role="status">{uploadStatus}</p>}
        </div>

        <div className="panel panel-query">
          <div className="panel-heading">
            <span className="step">02</span>
            <div><h2>{queryHeading}</h2><p>{queryDescription}</p></div>
          </div>
          <form onSubmit={ask} className="form-stack">
            <label>Search in<select value={selectedFileId} onChange={(event) => { setSelectedFileId(event.target.value); setResult(null); }}>
              <option value="">All my documents</option>
              {documents.map((document) => <option key={document.file_id} value={document.file_id}>{document.filename}</option>)}
            </select></label>
            <label>Question<textarea ref={questionRef} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="What are the key decisions in this document?" rows={5} /></label>
            <button type="submit" disabled={busy !== null}>{busy === "query" ? "Searching..." : "Ask the workspace"}</button>
          </form>
          {queryStatus && <p className="status" role="status">{queryStatus}</p>}
        </div>
      </section>

      {result && <section className="answer" aria-live="polite"><p className="kicker">Grounded answer</p><p className="answer-text">{result.answer}</p><h2>Retrieved context</h2>{result.contexts.length ? <ul>{result.contexts.map((context, index) => <li key={`${index}-${context.slice(0, 20)}`}>{context}</li>)}</ul> : <p>No context was returned.</p>}</section>}

      <section className="section" aria-label={documentsHeading}>
        <div className="panel">
          <div><h2>{documentsHeading}</h2><p>Only you can see and search these documents.</p></div>
          {documents.length === 0 ? (
            <p className="empty">No documents yet.</p>
          ) : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>Document</th><th>Uploaded</th><th><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {documents.map((document) => (
                    <tr key={document.file_id}>
                      <td>{document.filename}</td>
                      <td>{formatDate(document.upload_date)}</td>
                      <td><button type="button" className="button-quiet" disabled={busy !== null} onClick={() => removeDocument(document)}>Delete</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {documentsStatus && <p className="status" role="status">{documentsStatus}</p>}
        </div>
      </section>
    </>
  );
}
