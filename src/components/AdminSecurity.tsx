"use client";

import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import {
  actionLabel,
  auditQuery,
  browserName,
  entrySummary,
  hasNextPage,
  manilaDateTime,
  pageSummary,
  secondsLeftText,
} from "@/lib/admin-security";
import type { ActiveSession, AuditFilters, AuditPage, FailedLogins, LockedAccount } from "@/lib/admin-security";

const NO_FILTERS: AuditFilters = { user: "", action: "", date_from: "", date_to: "", page: 1 };

// The admin's Security panel: failed sign-ins, locked accounts (Unlock), active sessions
// (Log out) and the audit log. Accounts and security only: no project data. Every call is an
// /api/admin/* route that the backend accepts only from an admin.
export default function AdminSecurity() {
  const router = useRouter();
  const [failed, setFailed] = useState<FailedLogins | null>(null);
  const [locked, setLocked] = useState<LockedAccount[] | null>(null);
  const [sessions, setSessions] = useState<ActiveSession[] | null>(null);
  const [audit, setAudit] = useState<AuditPage | null>(null);
  const [draft, setDraft] = useState<AuditFilters>(NO_FILTERS);
  const [filters, setFilters] = useState<AuditFilters>(NO_FILTERS);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  const handleAuthFailure = useCallback((code: number) => {
    if (code === 401) {
      window.location.assign("/");
      return true;
    }
    if (code === 403) {
      router.refresh(); // no longer an admin: the server redirects to the right page
      return true;
    }
    return false;
  }, [router]);

  const loadSecurity = useCallback(async () => {
    const [failedResponse, lockedResponse, sessionsResponse] = await Promise.all([
      requestJson<FailedLogins>("/api/admin/security/failed-logins", undefined, "Could not load the failed sign-ins."),
      requestJson<LockedAccount[]>("/api/admin/security/locked", undefined, "Could not load the locked accounts."),
      requestJson<ActiveSession[]>("/api/admin/sessions", undefined, "Could not load the sessions."),
    ]);
    for (const response of [failedResponse, lockedResponse, sessionsResponse]) {
      if (!response.ok) {
        if (!handleAuthFailure(response.status)) setStatus(response.message);
        return;
      }
    }
    if (failedResponse.ok) setFailed(failedResponse.data);
    if (lockedResponse.ok) setLocked(lockedResponse.data);
    if (sessionsResponse.ok) setSessions(sessionsResponse.data);
    setNow(Date.now());
  }, [handleAuthFailure]);

  const loadAudit = useCallback(async (wanted: AuditFilters) => {
    const response = await requestJson<AuditPage>(`/api/admin/audit${auditQuery(wanted)}`, undefined, "Could not load the audit log.");
    if (response.ok) setAudit(response.data);
    else if (!handleAuthFailure(response.status)) setStatus(response.message);
  }, [handleAuthFailure]);

  useEffect(() => {
    let cancelled = false;
    async function loadInitial() {
      if (!cancelled) await loadSecurity();
    }
    void loadInitial();
    return () => {
      cancelled = true;
    };
  }, [loadSecurity]);

  useEffect(() => {
    let cancelled = false;
    async function loadPage() {
      if (!cancelled) await loadAudit(filters);
    }
    void loadPage();
    return () => {
      cancelled = true;
    };
  }, [filters, loadAudit]);

  // The lock countdown: a lock that ran out leaves the list without a reload.
  useEffect(() => {
    if (!locked || locked.length === 0) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [locked]);

  async function act(url: string, done: string, failure: string) {
    setBusy(true);
    setStatus("");
    const response = await requestJson<unknown>(url, { method: "POST" }, failure);
    setBusy(false);
    if (!response.ok) {
      if (!handleAuthFailure(response.status)) setStatus(response.message);
      return;
    }
    setStatus(done);
    await Promise.all([loadSecurity(), loadAudit(filters)]);
  }

  function applyFilters(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...draft, page: 1 });
  }

  const stillLocked = (locked ?? [])
    .map((account) => ({ ...account, left: Math.ceil((Date.parse(account.locked_until) - now) / 1000) }))
    .filter((account) => account.left > 0);

  return (
    <div className="admin-grid admin-security">
      <section className="section" aria-label="Security">
        <div className="security-head">
          <p className="kicker">Security</p>
          <button type="button" className="button-quiet" disabled={busy} onClick={() => { void loadSecurity(); void loadAudit(filters); }}>Refresh</button>
        </div>
        {status && <p className="status" role="status">{status}</p>}

        <div className="panel">
          <h3>Locked accounts</h3>
          {locked === null ? <p className="empty">Loading...</p> : stillLocked.length === 0 ? <p className="empty">No account is locked.</p> : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>User</th><th>Role</th><th>Locked for</th><th></th></tr></thead>
                <tbody>
                  {stillLocked.map((account) => (
                    <tr key={account.username}>
                      <td>{account.username}</td>
                      <td>{account.role}</td>
                      <td>{secondsLeftText(account.left)}</td>
                      <td>
                        <button type="button" className="button-quiet" disabled={busy}
                          onClick={() => act(`/api/admin/users/${encodeURIComponent(account.username)}/unlock`, `Unlocked ${account.username}.`, "Could not unlock the account.")}>
                          Unlock
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="panel">
          <h3>Failed sign-ins{failed && ` (last ${failed.hours} hours)`}</h3>
          {failed === null ? <p className="empty">Loading...</p> : failed.recent.length === 0 ? <p className="empty">No failed sign-ins.</p> : (
            <>
              <div className="security-counts">
                <p><strong>By account:</strong> {failed.by_account.map((row) => `${row.value ?? "—"} (${row.attempts})`).join(", ")}</p>
                <p><strong>By IP:</strong> {failed.by_ip.map((row) => `${row.value ?? "unknown"} (${row.attempts})`).join(", ")}</p>
              </div>
              <div className="table-scroll">
                <table className="data-table">
                  <thead><tr><th>Time</th><th>Account</th><th>IP</th><th>Reason</th></tr></thead>
                  <tbody>
                    {failed.recent.map((entry) => (
                      <tr key={entry.id}>
                        <td>{manilaDateTime(entry.created_at)}</td>
                        <td>{entry.actor ?? "—"}</td>
                        <td>{entry.ip_address ?? "—"}</td>
                        <td>{entrySummary(entry)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>

        <div className="panel">
          <h3>Active sessions</h3>
          {sessions === null ? <p className="empty">Loading...</p> : sessions.length === 0 ? <p className="empty">No active sessions.</p> : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>User</th><th>Signed in</th><th>Last seen</th><th>IP</th><th>Browser</th><th></th></tr></thead>
                <tbody>
                  {sessions.map((session) => (
                    <tr key={session.id}>
                      <td>{session.username}{session.current && <span className="self-note"> · this session</span>}</td>
                      <td>{manilaDateTime(session.created_at)}</td>
                      <td>{manilaDateTime(session.last_seen_at)}</td>
                      <td>{session.ip_address ?? "—"}</td>
                      <td title={session.user_agent ?? undefined}>{browserName(session.user_agent)}</td>
                      <td>
                        {!session.current && (
                          <button type="button" className="button-quiet admin-delete-user" disabled={busy}
                            onClick={() => act(`/api/admin/sessions/${encodeURIComponent(session.id)}/revoke`, `Logged out a session of ${session.username}.`, "Could not end the session.")}>
                            Log out
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="panel">
          <h3>Audit log</h3>
          <form className="security-filters" onSubmit={applyFilters}>
            <label>User <input value={draft.user} maxLength={320} onChange={(event) => setDraft({ ...draft, user: event.target.value })} /></label>
            <label>Action
              <select value={draft.action} onChange={(event) => setDraft({ ...draft, action: event.target.value })}>
                <option value="">All actions</option>
                {(audit?.actions ?? []).map((action) => <option key={action} value={action}>{actionLabel(action)}</option>)}
              </select>
            </label>
            <label>From <input type="date" value={draft.date_from} onChange={(event) => setDraft({ ...draft, date_from: event.target.value })} /></label>
            <label>To <input type="date" value={draft.date_to} onChange={(event) => setDraft({ ...draft, date_to: event.target.value })} /></label>
            <button type="submit" className="button-quiet">Apply</button>
            <button type="button" className="button-quiet" onClick={() => { setDraft(NO_FILTERS); setFilters(NO_FILTERS); }}>Clear</button>
          </form>
          {audit === null ? <p className="empty">Loading...</p> : audit.entries.length === 0 ? <p className="empty">No entries.</p> : (
            <>
              <div className="table-scroll">
                <table className="data-table">
                  <thead><tr><th>Time</th><th>User</th><th>IP</th><th>Action</th><th>Target</th></tr></thead>
                  <tbody>
                    {audit.entries.map((entry) => (
                      <tr key={entry.id}>
                        <td>{manilaDateTime(entry.created_at)}</td>
                        <td>{entry.actor ?? "—"}{entry.actor_role && <span className="self-note"> · {entry.actor_role}</span>}</td>
                        <td>{entry.ip_address ?? "—"}</td>
                        <td>{actionLabel(entry.action)}</td>
                        <td>{entrySummary(entry)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="security-pager">
                <button type="button" className="button-quiet" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Previous</button>
                <span>{pageSummary(audit.page, audit.page_size, audit.total)}</span>
                <button type="button" className="button-quiet" disabled={!hasNextPage(audit.page, audit.page_size, audit.total)} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>Next</button>
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
