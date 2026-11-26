import type { ReactNode } from "react";
import { roleLabel } from "@/lib/roles";
import GeometricBanner from "./GeometricBanner";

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

// The masthead shared by every dashboard: the geometric banner, then the kicker / heading /
// intro. The signed-in user is shown in the sidebar on wide screens; the "Signed in as" line is
// kept for narrow screens, where the sidebar is hidden (components/Header.tsx).
export default function DashboardShell({ className, kicker, title, intro, username, role, children }: Props) {
  return (
    <main className={`shell ${className}`}>
      <GeometricBanner />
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
