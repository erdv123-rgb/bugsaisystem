"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import {
  CHANGE_PASSWORD_URL,
  cleanDisplayName,
  DISPLAY_NAME_MAX_LENGTH,
  formatDay,
  formatMoment,
  initialsOf,
  MAX_PASSWORD_LENGTH,
  MIN_PASSWORD_LENGTH,
  parseProfile,
  passwordChangeProblem,
  PROFILE_URL,
  signInMethod,
} from "@/lib/profile";
import type { Profile } from "@/lib/profile";
import { roleLabel } from "@/lib/roles";
import "@/styles/dashboards/profile.css";

type ProjectLink = { id: string; project_code: string; name: string; location: string };
type Props = { initial: Profile; projects: ProjectLink[]; projectsError?: string };

const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// The profile page: header (initials, name, username, role), account details (read-only), the
// projects the user is a member of, Security (change password, last sign-in) and Logout. Only the
// display name can be edited here; the username, email and role cannot (roles: the admin).
export default function ProfileView({ initial, projects, projectsError }: Props) {
  const router = useRouter();
  const [profile, setProfile] = useState(initial);
  const [signingOut, setSigningOut] = useState(false);

  async function signOut() {
    setSigningOut(true);
    await requestJson("/api/auth/logout", { method: "POST" }, "Sign-out failed.");
    router.replace("/");
  }

  const created = formatDay(profile.created_at);
  const lastLogin = formatMoment(profile.last_login_at);

  return (
    <div className="pf">
      <section className="pf-card pf-head" aria-label="Your profile">
        <span className="pf-avatar" aria-hidden="true">{initialsOf(profile.name, profile.username)}</span>
        <div className="pf-head-text">
          <NameEditor profile={profile} onSaved={(updated) => { setProfile(updated); router.refresh(); }} />
          <p className="pf-username">@{profile.username}</p>
          <span className={`pf-role pf-role-${profile.role}`}>{roleLabel(profile.role)}</span>
        </div>
      </section>

      <div className="pf-grid">
        <section className="pf-card" aria-labelledby="pf-account-title">
          <h2 id="pf-account-title">Account details</h2>
          <dl className="pf-details">
            <div><dt>Email</dt><dd>{profile.email ?? "Not set"}</dd></div>
            <div><dt>Username</dt><dd>{profile.username}</dd></div>
            <div><dt>Role</dt><dd>{roleLabel(profile.role)}</dd></div>
            <div><dt>Sign-in method</dt><dd>{signInMethod(profile)}</dd></div>
            {created && <div><dt>Account created</dt><dd>{created}</dd></div>}
          </dl>
          <p className="pf-note">The username, email and role cannot be changed here. Roles are changed by the administrator.</p>
        </section>

        {(projects.length > 0 || projectsError) && (
          <section className="pf-card" aria-labelledby="pf-projects-title">
            <h2 id="pf-projects-title">Projects</h2>
            {projectsError ? (
              <p className="pf-error" role="alert">{projectsError}</p>
            ) : (
              <ul className="pf-projects">
                {projects.map((project) => (
                  <li key={project.id}>
                    <Link href={`/dashboard/projects/${encodeURIComponent(project.id)}`}>
                      <span className="pf-project-code">{project.project_code}</span>
                      <span className="pf-project-name">{project.name}</span>
                      <span className="pf-project-meta">{project.location}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        <section className="pf-card pf-security" aria-labelledby="pf-security-title">
          <h2 id="pf-security-title">Security</h2>
          <p className="pf-last-login">{lastLogin ? <>Last sign-in before this one: <strong>{lastLogin}</strong></> : "No earlier sign-in recorded."}</p>
          {profile.has_password ? (
            <PasswordForm onSignedOut={() => router.replace("/")} />
          ) : (
            <p className="pf-note">You sign in with Google. To create a password for this system, sign out and continue with Google again; you will be asked to create one.</p>
          )}
          {profile.google_linked && profile.has_password && (
            <p className="pf-note">You can also continue with Google. This password is only for this system; your Google password is never used here.</p>
          )}
        </section>
      </div>

      <div className="pf-logout">
        <button type="button" className="pf-logout-button" onClick={() => void signOut()} disabled={signingOut}>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M14 4h5v16h-5M10 8l-4 4 4 4M6 12h10" /></svg>
          {signingOut ? "Signing out…" : "Log out"}
        </button>
      </div>
    </div>
  );
}

// The display name with Edit, Save and Cancel (the only editable field).
function NameEditor({ profile, onSaved }: { profile: Profile; onSaved: (profile: Profile) => void }) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(profile.name ?? "");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const cleaned = cleanDisplayName(value);
    if (!cleaned.ok) return setProblem(cleaned.message);
    setBusy(true);
    setProblem("");
    const response = await requestJson<unknown>(PROFILE_URL, json("PATCH", { name: cleaned.name }), "Your name could not be saved.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setProblem(response.message);
    }
    const updated = parseProfile(response.data);
    if (!updated) return setProblem("The answer could not be read. Reload the page.");
    setEditing(false);
    setNotice("Name saved.");
    onSaved(updated);
  }

  if (!editing) {
    return (
      <div className="pf-name-row">
        <h2 className="pf-name">{profile.name || profile.username}</h2>
        <button type="button" className="button-quiet pf-small" onClick={() => { setValue(profile.name ?? ""); setProblem(""); setNotice(""); setEditing(true); }}>
          {profile.name ? "Edit name" : "Add your name"}
        </button>
        {notice && <p className="pf-success" role="status">{notice}</p>}
      </div>
    );
  }
  return (
    <form className="pf-name-form" onSubmit={save}>
      <label>
        <span>Display name</span>
        <input value={value} onChange={(event) => setValue(event.target.value)} maxLength={DISPLAY_NAME_MAX_LENGTH * 2} autoComplete="name" autoFocus disabled={busy} />
      </label>
      <div className="pf-actions">
        <button type="submit" className="pf-small" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
        <button type="button" className="button-quiet pf-small" onClick={() => setEditing(false)} disabled={busy}>Cancel</button>
      </div>
      {problem && <p className="pf-error" role="alert">{problem}</p>}
    </form>
  );
}

// Change password: current, new and confirmation. Afterwards the other devices are signed out and
// this browser stays signed in (the backend sends a new session).
function PasswordForm({ onSignedOut }: { onSignedOut: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setNotice("");
    const issue = passwordChangeProblem(current, next, confirmation);
    if (issue) return setProblem(issue);
    setBusy(true);
    setProblem("");
    const response = await requestJson<unknown>(
      CHANGE_PASSWORD_URL,
      json("POST", { current_password: current, new_password: next, new_password_confirmation: confirmation }),
      "Your password could not be changed.",
    );
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return onSignedOut();
      return setProblem(response.message);
    }
    setCurrent("");
    setNext("");
    setConfirmation("");
    setNotice("Password changed. You stay signed in here; your other devices were signed out.");
  }

  return (
    <form className="pf-password" onSubmit={submit} noValidate>
      <h3>Change password</h3>
      <label>
        <span>Current password</span>
        <input type="password" value={current} onChange={(event) => setCurrent(event.target.value)} autoComplete="current-password" maxLength={MAX_PASSWORD_LENGTH} disabled={busy} />
      </label>
      <label>
        <span>New password</span>
        <input type="password" value={next} onChange={(event) => setNext(event.target.value)} autoComplete="new-password" maxLength={MAX_PASSWORD_LENGTH} disabled={busy} aria-describedby="pf-password-rule" />
        <small id="pf-password-rule">{MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters.</small>
      </label>
      <label>
        <span>Confirm new password</span>
        <input type="password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="new-password" maxLength={MAX_PASSWORD_LENGTH} disabled={busy} />
      </label>
      {problem && <p className="pf-error" role="alert">{problem}</p>}
      {notice && <p className="pf-success" role="status">{notice}</p>}
      <div className="pf-actions">
        <button type="submit" disabled={busy}>{busy ? "Changing…" : "Change password"}</button>
      </div>
    </form>
  );
}
