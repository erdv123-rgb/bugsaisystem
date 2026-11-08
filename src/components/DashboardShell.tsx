import type { ReactNode } from "react";
import { roleLabel } from "@/lib/roles";

type Props = {
  /** Role-specific class (for example "dash-admin") used by that role's stylesheet. */
  className: string;
  kicker: string;
  title: string;
  intro: string;
  username: string;
  role: string;
  children: ReactNode;
};

// The masthead shared by every dashboard: same kicker / heading / intro / "Signed in as"
// line as the original workspace page. Sign out is in the sidebar (components/Header.tsx).
export default function DashboardShell({ className, kicker, title, intro, username, role, children }: Props) {
  return (
    <main className={`shell ${className}`}>
      <header className="masthead">
        <p className="kicker">{kicker}</p>
        <h1>{title}</h1>
        <p className="intro">{intro}</p>
        <p className="session">
          <span>Signed in as <strong>{username}</strong>{` · ${roleLabel(role)}`}</span>
        </p>
      </header>
      {children}
    </main>
  );
}
