"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { ROLE_LABELS } from "@/lib/roles";
import { confirmsDeletion, deletionPrompt, deletionSummary, userDeletionUrl } from "@/lib/user-deletion";

type AdminUser = {
  username: string;
  email: string | null;
  name: string | null;
  role: string;
  is_active: boolean;
  has_password: boolean;
  google_linked: boolean;
};

const ROLE_OPTIONS = ["pending", "admin", "site_engineer", "manager", "contractor"];

// Admin-only controls. Every action is an /api/admin/* call that the backend accepts
// only from an admin (database role); hiding this component would not be enough.
export default function AdminConsole({ currentUsername }: { currentUsername: string }) {
  const router = useRouter();
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [usersStatus, setUsersStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const handleAuthFailure = useCallback((status: number) => {
    if (status === 401) {
      window.location.assign("/");
      return true;
    }
    if (status === 403) {
      router.refresh(); // no longer an admin: the server redirects to the right page
      return true;
    }
    return false;
  }, [router]);

  const loadUsers = useCallback(async () => {
    const response = await requestJson<AdminUser[]>("/api/admin/users", undefined, "Could not load users.");
    if (response.ok) setUsers(response.data);
    else if (!handleAuthFailure(response.status)) setUsersStatus(response.message);
  }, [handleAuthFailure]);

  useEffect(() => {
    let cancelled = false;
    async function loadInitial() {
      const usersResponse = await requestJson<AdminUser[]>("/api/admin/users", undefined, "Could not load users.");
      if (cancelled) return;
      if (usersResponse.ok) setUsers(usersResponse.data);
      else if (!handleAuthFailure(usersResponse.status)) setUsersStatus(usersResponse.message);
    }
    void loadInitial();
    return () => {
      cancelled = true;
    };
  }, [handleAuthFailure]);

  async function updateUser(user: AdminUser, change: { role?: string; is_active?: boolean }) {
    setBusy(true);
    setUsersStatus("");
    const response = await requestJson<AdminUser>(
      `/api/admin/users/${encodeURIComponent(user.username)}`,
      { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(change) },
      "Could not update the user.",
    );
    setBusy(false);
    if (!response.ok) {
      if (!handleAuthFailure(response.status)) setUsersStatus(response.message);
      return;
    }
    setUsersStatus(`Updated ${user.username}.`);
    await loadUsers();
    router.refresh(); // refresh the overview numbers
  }

  async function deleteUser(user: AdminUser) {
    const typed = window.prompt(deletionPrompt(user.username), "");
    if (typed === null) return;
    if (!confirmsDeletion(typed, user.username)) {
      setUsersStatus(`Not deleted: type ${user.username} exactly to confirm.`);
      return;
    }
    setBusy(true);
    setUsersStatus("");
    const response = await requestJson<{ username: string; counts: Record<string, number> }>(
      userDeletionUrl(user.username),
      { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm_username: typed.trim() }) },
      "Could not delete the account.",
    );
    setBusy(false);
    if (!response.ok) {
      if (!handleAuthFailure(response.status)) setUsersStatus(response.message);
      return;
    }
    setUsersStatus(deletionSummary(response.data.username, response.data.counts));
    await loadUsers();
    router.refresh(); // refresh the overview numbers
  }

  return (
    <div className="admin-grid">
      <section className="section" aria-label="User and role management">
        <p className="kicker">User Management</p>
        <div className="panel">
          {users === null ? <p className="empty">Loading users...</p> : users.length === 0 ? <p className="empty">No users yet.</p> : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>User</th><th>Email</th><th>Sign-in</th><th>Role</th><th>Status</th></tr></thead>
                <tbody>
                  {users.map((user) => {
                    const isSelf = user.username === currentUsername;
                    const methods = [user.has_password && "Password", user.google_linked && "Google"].filter(Boolean).join(" + ") || "—";
                    return (
                      <tr key={user.username} className={user.is_active ? undefined : "row-muted"}>
                        <td>{user.name ? `${user.name} (${user.username})` : user.username}{isSelf && <span className="self-note"> · you</span>}</td>
                        <td>{user.email ?? "—"}</td>
                        <td>{methods}</td>
                        <td>
                          <select aria-label={`Role of ${user.username}`} value={user.role} disabled={busy || isSelf} onChange={(event) => updateUser(user, { role: event.target.value })}>
                            {ROLE_OPTIONS.map((role) => <option key={role} value={role}>{ROLE_LABELS[role]}</option>)}
                          </select>
                        </td>
                        <td>
                          <button type="button" className="button-quiet" disabled={busy || isSelf} onClick={() => updateUser(user, { is_active: !user.is_active })}>
                            {user.is_active ? "Deactivate" : "Activate"}
                          </button>
                          {!isSelf && (
                            <button type="button" className="button-quiet admin-delete-user" disabled={busy} onClick={() => deleteUser(user)}>Delete account</button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {usersStatus && <p className="status" role="status">{usersStatus}</p>}
        </div>
      </section>
    </div>
  );
}
