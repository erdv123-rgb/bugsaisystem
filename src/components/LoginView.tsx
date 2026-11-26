"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { authErrorMessage } from "@/lib/auth-errors";
import { dashboardPathFor } from "@/lib/roles";
import BrandLogo from "./BrandLogo";
import LoginScene from "./LoginScene";
import "@/styles/auth/login.css";

// A small line icon at the start of a sign-in field (decorative: the field has its own label).
function FieldIcon({ path }: { path: string }) {
  return (
    <svg className="login-field-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

type SessionUser = { username: string; role: string };
type PendingSetup = { username: string; email: string | null };

// Sign-in page: email/username + password, "Continue with Google", and the
// "Create your password" step after a first Google sign-in. A signed-in user is sent
// to the dashboard of the role the backend reports.
export default function LoginView() {
  const router = useRouter();
  const [checked, setChecked] = useState(false);
  const [googleEnabled, setGoogleEnabled] = useState(false);
  const [setup, setSetup] = useState<PendingSetup | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loginName, setLoginName] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loginStatus, setLoginStatus] = useState("");
  const [busy, setBusy] = useState<"login" | "setup" | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function checkSession() {
      // A failed Google sign-in comes back as /?auth_error=<code>. Show it once, then
      // remove it from the address bar.
      const authError = new URLSearchParams(window.location.search).get("auth_error");
      if (authError) window.history.replaceState(null, "", window.location.pathname);

      // After Google redirects back, the browser only sends the session cookie to
      // same-site requests, so the session is checked here as well as on the server.
      const response = await requestJson<SessionUser>("/api/auth/me", undefined, "Could not check your session.");
      if (cancelled) return;
      if (response.ok) {
        router.replace(dashboardPathFor(response.data.role));
        return;
      }
      // Verified by Google but no password yet? Then finish registration first.
      const pending = await requestJson<PendingSetup>("/api/auth/password-setup", undefined, "");
      if (cancelled) return;
      if (pending.ok) setSetup(pending.data);
      if (authError) setLoginStatus(authErrorMessage(authError));
      else if (response.status !== 401) setLoginStatus(response.message);
      const providers = await requestJson<{ google: boolean }>("/api/auth/providers", undefined, "");
      if (cancelled) return;
      setGoogleEnabled(providers.ok && providers.data.google === true);
      setChecked(true);
    }
    void checkSession();
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!loginName.trim() || !password) {
      setLoginStatus("Enter your email (or username) and password.");
      return;
    }

    setBusy("login");
    setLoginStatus("");
    const response = await requestJson<SessionUser>(
      "/api/auth/login",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: loginName, password }) },
      "Sign-in failed.",
    );
    setPassword("");
    if (!response.ok) {
      setBusy(null);
      setLoginStatus(response.message);
      return;
    }
    router.replace(dashboardPathFor(response.data.role));
  }

  async function createPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!newPassword || newPassword !== confirmPassword) {
      setLoginStatus("Enter the same new password in both fields.");
      return;
    }

    setBusy("setup");
    setLoginStatus("");
    const response = await requestJson<SessionUser>(
      "/api/auth/password-setup",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: newPassword, password_confirmation: confirmPassword }) },
      "Could not create your password.",
    );
    setNewPassword("");
    setConfirmPassword("");
    if (!response.ok) {
      setBusy(null);
      setLoginStatus(response.message);
      if (response.status === 400 || response.status === 403 || response.status === 404 || response.status === 409) setSetup(null);
      return;
    }
    router.replace(dashboardPathFor(response.data.role));
  }

  async function cancelSetup() {
    await requestJson("/api/auth/logout", { method: "POST" }, "");
    setSetup(null);
    setLoginStatus("");
  }

  return (
    <main className="shell login-shell">
      <LoginScene />
      {checked && setup && (
        <section className="auth-grid" aria-label="Create your password">
          <div className="panel login-card">
            <div className="panel-heading">
              <div><h2>Create your password</h2><p>Google verified {setup.email ?? setup.username}. Create a password for your Construction System account. Do not use your Google password. You will sign in with your email and this password from now on.</p></div>
            </div>
            <form onSubmit={createPassword} className="form-stack">
              <label>New password<input type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} autoComplete="new-password" minLength={10} /></label>
              <label>Confirm password<input type="password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} autoComplete="new-password" minLength={10} /></label>
              <button type="submit" className="login-submit" disabled={busy !== null}>{busy === "setup" ? "Creating account..." : "Create password"}</button>
              <button type="button" className="login-google" disabled={busy !== null} onClick={cancelSetup}>Cancel</button>
            </form>
            {loginStatus && <p className="status" role="status">{loginStatus}</p>}
          </div>
        </section>
      )}

      {checked && !setup && (
        <section className="auth-grid" aria-label="Sign in">
          <div className="panel login-card">
            <div className="login-brand">
              <BrandLogo />
              <span>BUGSAI</span>
            </div>
            <h2 className="login-title">Sign in</h2>
            <p className="login-sub">Welcome back! Use your email and Construction System password.</p>
            <form onSubmit={signIn} className="form-stack">
              <label className="login-field">
                <span className="login-sr">Email or username</span>
                <FieldIcon path="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0" />
                <input value={loginName} onChange={(event) => setLoginName(event.target.value)} autoComplete="username" maxLength={320} placeholder="Email or username" />
              </label>
              <label className="login-field">
                <span className="login-sr">Password</span>
                <FieldIcon path="M6 11h12v10H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3" />
                <input type={showPassword ? "text" : "password"} value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" placeholder="Password" />
                <button
                  type="button"
                  className="login-eye"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword((shown) => !shown)}
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
                    <circle cx="12" cy="12" r="3" />
                    {!showPassword && <path d="M4 4l16 16" />}
                  </svg>
                </button>
              </label>
              <button type="submit" className="login-submit" disabled={busy !== null}>{busy === "login" ? "Signing in..." : "Sign in"}</button>
              {googleEnabled && (
                <>
                  <p className="login-or"><span>New here?</span></p>
                  <button type="button" className="login-google" disabled={busy !== null} onClick={() => window.location.assign("/api/auth/google/start")}>Continue with Google</button>
                </>
              )}
            </form>
            {loginStatus && <p className="status" role="status">{loginStatus}</p>}
          </div>
        </section>
      )}
    </main>
  );
}
