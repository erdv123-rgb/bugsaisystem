"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { isNavItemActive, navItemsFor, PROFILE_ITEM } from "@/lib/navigation";
import { roleLabel } from "@/lib/roles";
import BrandLogo from "./BrandLogo";
import "@/styles/sidebar.css";
import "@/styles/header.css";

// Wide screens show the sidebar all the time (the same width as in src/styles/header.css);
// narrower ones keep the Menu button that slides it in.
const WIDE_QUERY = "(min-width: 1024px)";
function subscribeWide(onChange: () => void) {
  const query = window.matchMedia(WIDE_QUERY);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
const isWide = () => window.matchMedia(WIDE_QUERY).matches;

// Small line icons for the sidebar items (decorative: the label is the link text).
const ICONS: Record<string, string> = {
  Home: "M3 11.5 12 4l9 7.5M5.5 9.5V20h13V9.5",
  Forms: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  Projects: "M3 7h7l2 2h9v11H3zM3 7V5h7",
  Profile: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20a7.5 7.5 0 0 1 15 0",
};

function NavIcon({ label }: { label: string }) {
  const path = ICONS[label];
  if (!path) return null;
  return (
    <svg className="sb-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

// Shared sidebar for signed-in pages: the logo at the top, the main navigation below it.
// Rendered once by src/app/dashboard/layout.tsx, with the signed-in user's role (items such as
// Projects are hidden from roles that may not open them; the backend checks again).
// The shared sidebar style (src/styles/sidebar.css, the same as the project sidebar): on wide
// screens always shown on the left; on narrower ones the ☰ button (top-left) slides it in. It
// closes after navigating, on a click outside it, with Escape, or with the button again.
export default function Header({ role, username }: { role: string | null; username?: string | null }) {
  const pathname = usePathname();
  const router = useRouter();
  // The server renders the wide layout; narrow screens switch after loading.
  const wide = useSyncExternalStore(subscribeWide, isWide, () => true);
  const [signingOut, setSigningOut] = useState(false);

  // Ends the session on the backend (the logout route), then goes back to the sign-in page.
  async function signOut() {
    setSigningOut(true);
    await requestJson("/api/auth/logout", { method: "POST" }, "Sign-out failed.");
    router.replace("/");
  }

  // The sidebar is open for the page it was opened on, so it closes by itself after navigating.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn !== null && openOn === pathname;

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpenOn(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <>
      <button
        type="button"
        className="site-nav-toggle sb-menu"
        aria-expanded={open}
        aria-controls="site-sidebar"
        aria-label={open ? "Close menu" : "Open menu"}
        onClick={() => setOpenOn(open ? null : pathname)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <path d={open ? "M6 6l12 12M18 6 6 18" : "M4 7h16M4 12h16M4 17h16"} />
        </svg>
      </button>
      {open && <div className="site-sidebar-backdrop sb-backdrop" onClick={() => setOpenOn(null)} aria-hidden="true" />}
      <header id="site-sidebar" className={open ? "site-header sb-panel is-open" : "site-header sb-panel"} inert={!open && !wide}>
        <div className="sb-brand">
          <BrandLogo variant="tile" />
          <p className="sb-brand-name">BUGSAI</p>
        </div>
        {username && (
          <Link className="site-profile sb-card" href="/dashboard/profile" title="Open your profile">
            <span className="sb-avatar" aria-hidden="true">{username.trim().charAt(0).toUpperCase() || "?"}</span>
            <p className="site-profile-welcome">Welcome back,</p>
            <p className="site-profile-name">{username}</p>
            {role !== null && <span className="site-profile-role">{roleLabel(role)}</span>}
          </Link>
        )}
        <nav className="site-nav" aria-label="Main">
          <ul className="sb-list">
            {navItemsFor(role).map((item) => {
              const active = isNavItemActive(pathname, item);
              return (
                <li key={item.label}>
                  {item.href ? (
                    <Link
                      href={item.href}
                      className={active ? "sb-link is-active" : "sb-link"}
                      aria-current={active ? "page" : undefined}
                    >
                      <NavIcon label={item.label} />
                      {item.label}
                    </Link>
                  ) : (
                    <span className="sb-link is-unavailable" aria-disabled="true" title={`${item.label} is not available yet`}>
                      <NavIcon label={item.label} />
                      {item.label}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </nav>
        {role !== null && (
          <div className="sb-footer">
            <p className="sb-group-label">Account</p>
            {PROFILE_ITEM.href && (
              <Link
                href={PROFILE_ITEM.href}
                className={isNavItemActive(pathname, PROFILE_ITEM) ? "sb-link is-active" : "sb-link"}
                aria-current={isNavItemActive(pathname, PROFILE_ITEM) ? "page" : undefined}
              >
                <NavIcon label="Profile" />
                Profile
              </Link>
            )}
            <button type="button" className="sb-link" onClick={() => void signOut()} disabled={signingOut}>
              <svg className="sb-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M14 4h5v16h-5M10 8l-4 4 4 4M6 12h10" />
              </svg>
              {signingOut ? "Signing out…" : "Sign out"}
            </button>
          </div>
        )}
      </header>
    </>
  );
}
