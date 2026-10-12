import Link from "next/link";
import type { ReactNode } from "react";
import "@/styles/forms/forms.css";

type Props = { title: string; code?: string | null; children: ReactNode };

// Page frame for one official form preview.
export default function FormPreviewPage({ title, code, children }: Props) {
  return (
    <main className="shell forms-shell">
      <header className="masthead forms-masthead">
        <p className="kicker">Official form preview{code ? ` · ${code}` : ""}</p>
        <h1>{title}</h1>
        <p className="intro">The official form, displayed as a fixed document. Values will come from scanned forms (OCR), the project and the system; until then the blank official form is shown.</p>
      </header>
      <p className="form-back no-print"><Link href="/dashboard/forms">← All forms</Link></p>
      {children}
    </main>
  );
}
