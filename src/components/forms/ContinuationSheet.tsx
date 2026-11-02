"use client";

import type { CSSProperties } from "react";
import { PageNumber, Placed, TemplatePage, Value } from "./FormView";

type Props = {
  /** The form's title, e.g. "WEEKLY ACCOMPLISHMENT REPORT". */
  title: string;
  /** One line under the title: the report's number and period. */
  subtitle: string;
  /** The items that did not fit on the form, under their section names. */
  sections: { title: string; items: string[] }[];
  /** The form's code in the footer (none for a form without one). */
  code?: string;
  pageNumber: number;
  total: number;
};

// A plain portrait page (612 x 936 points) after page 1 of a report, with the items that did not
// fit in their cells, in the form's font. Used by the weekly and monthly reports.
export default function ContinuationSheet({ title, subtitle, sections, code, pageNumber, total }: Props) {
  return (
    <TemplatePage width={612} height={936} label={`${title}, page ${pageNumber} of ${total} (continuation sheet)`}>
      <Placed box={[72, 60, 541, 870]} className="tpl-continuation">
        <p className="tpl-continuation-title" style={{ "--fs": 13 } as CSSProperties}>{title}</p>
        <p style={{ "--fs": 9.5 } as CSSProperties}>Continuation sheet · {subtitle}</p>
        {sections.map((section) => (
          <section key={section.title}>
            <h2 style={{ "--fs": 10 } as CSSProperties}>{section.title} (continued from page 1)</h2>
            <ul style={{ "--fs": 9 } as CSSProperties}>
              {section.items.map((item, index) => <li key={index}>{item}</li>)}
            </ul>
          </section>
        ))}
      </Placed>
      {code && <Value box={[72, 888.5, 300, 900]} field={code} size={9.5} />}
      <PageNumber box={[460, 888.5, 541, 900]} text={`Page ${pageNumber} of ${total}`} size={9.5} italic={false} />
    </TemplatePage>
  );
}
