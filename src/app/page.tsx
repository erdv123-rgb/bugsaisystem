"use client";

import { useState } from "react";
import type { FormEvent } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const apiKey = process.env.NEXT_PUBLIC_API_KEY;

type QueryResult = {
  answer: string;
  contexts: string[];
};

export default function HomePage() {
  const [userId, setUserId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<QueryResult | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState<"upload" | "query" | null>(null);

  const headers = new Headers();
  if (apiKey) headers.set("X-API-Key", apiKey);

  async function ingest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!userId || !file) {
      setStatus("Enter a user ID and choose a document.");
      return;
    }

    setBusy("upload");
    setStatus("");
    const body = new FormData();
    body.append("user_id", userId);
    body.append("file", file);

    try {
      const response = await fetch(`${apiUrl}/api/v1/documents/ingest`, {
        method: "POST",
        headers,
        body,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "Upload failed.");
      setStatus(`Indexed ${data.filename} (${data.chunks_stored} chunks).`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Upload failed.");
    } finally {
      setBusy(null);
    }
  }

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!userId || !query) {
      setStatus("Enter a user ID and a question.");
      return;
    }

    setBusy("query");
    setStatus("");
    try {
      const response = await fetch(`${apiUrl}/api/v1/query`, {
        method: "POST",
        headers: new Headers([...headers.entries(), ["Content-Type", "application/json"]]),
        body: JSON.stringify({ user_id: userId, query }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "Query failed.");
      setResult(data as QueryResult);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Query failed.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="shell">
      <header className="masthead">
        <p className="kicker">Document intelligence workspace</p>
        <h1>Ask your documents better questions.</h1>
        <p className="intro">Index a document, then search its meaning with grounded answers from the RAG backend.</p>
      </header>

      <section className="workspace" aria-label="Document workspace">
        <div className="panel">
          <div className="panel-heading">
            <span className="step">01</span>
            <div><h2>Index a document</h2><p>Give your workspace a user identity and add a source file.</p></div>
          </div>
          <form onSubmit={ingest} className="form-stack">
            <label>User ID<input value={userId} onChange={(event) => setUserId(event.target.value)} placeholder="team-alpha" /></label>
            <label>Document<input type="file" onChange={(event) => setFile(event.target.files?.[0] ?? null)} /></label>
            <button type="submit" disabled={busy !== null}>{busy === "upload" ? "Indexing..." : "Index document"}</button>
          </form>
        </div>

        <div className="panel panel-query">
          <div className="panel-heading">
            <span className="step">02</span>
            <div><h2>Ask a question</h2><p>Answers stay scoped to the documents indexed for this user.</p></div>
          </div>
          <form onSubmit={ask} className="form-stack">
            <label>Question<textarea value={query} onChange={(event) => setQuery(event.target.value)} placeholder="What are the key decisions in this document?" rows={5} /></label>
            <button type="submit" disabled={busy !== null}>{busy === "query" ? "Searching..." : "Ask the workspace"}</button>
          </form>
        </div>
      </section>

      {status && <p className="status" role="status">{status}</p>}
      {result && <section className="answer" aria-live="polite"><p className="kicker">Grounded answer</p><p className="answer-text">{result.answer}</p><h2>Retrieved context</h2>{result.contexts.length ? <ul>{result.contexts.map((context, index) => <li key={`${index}-${context.slice(0, 20)}`}>{context}</li>)}</ul> : <p>No context was returned.</p>}</section>}
    </main>
  );
}
