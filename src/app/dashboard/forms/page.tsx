import type { Metadata } from "next";
import Link from "next/link";
import { FORM_PREVIEWS } from "@/lib/forms/definitions";
import { requireFormViewer } from "@/lib/forms/access";
import "@/styles/forms/forms.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Official forms (preview)" };

// Form selection page for the official form previews.
export default async function FormsIndexPage() {
  await requireFormViewer();

  return (
    <main className="shell forms-shell">
      <header className="masthead forms-masthead">
        <p className="kicker">Official forms · preview</p>
        <h1>Official forms.</h1>
        <p className="intro">The Engineering and Construction Office forms, displayed as fixed official documents. Values will be placed on them from scanned forms (OCR), the project and the system; until then each form is shown blank.</p>
      </header>
      <ul className="forms-index">
        {FORM_PREVIEWS.map((form) => (
          <li key={form.slug}>
            <Link href={`/dashboard/forms/${form.slug}`} className="forms-index-card">
              <span className="forms-index-code">{form.code ?? "Engineering and Construction Office"}</span>
              <span className="forms-index-name">{form.name}</span>
              <span className="forms-index-text">{form.description}</span>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
