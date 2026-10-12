"use client";

// Shown when a dashboard cannot load (for example the backend is offline).
// No error details are displayed.
export default function DashboardError({ reset }: { reset: () => void }) {
  return (
    <main className="shell">
      <header className="masthead">
        <p className="kicker">Document intelligence workspace</p>
        <h1>Dashboard unavailable.</h1>
        <p className="intro">The document service could not be reached. Please try again in a moment.</p>
      </header>
      <section className="workspace" aria-label="Error">
        <div className="panel">
          <div className="panel-heading"><div><h2>Something went wrong</h2><p>Your data is safe. Try again, or sign in again if the problem continues.</p></div></div>
          <div className="form-stack">
            <button type="button" onClick={reset}>Try again</button>
            <button type="button" onClick={() => window.location.assign("/")}>Back to sign in</button>
          </div>
        </div>
      </section>
    </main>
  );
}
