"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { downloadDocx, downloadPdf } from "@/lib/doc-export";
import type { DocModel } from "@/lib/doc-export";
import {
  EXECUTIVE_REPORT_TITLE,
  executiveReportDocument,
  executiveReportFileName,
  executiveReportUrl,
  executiveSummary,
  longDate,
  money,
  parseExecutiveReport,
  pct,
  signedPct,
  statusText,
} from "@/lib/executive-report";
import type { ExecutiveReport } from "@/lib/executive-report";

type Props = {
  projectId: string;
  /** Today in Manila (YYYY-MM-DD): the latest date the report can be made for. */
  today: string;
  /** The contractor chosen in the Memoranda (addressed like the letters); "" = the only one, or none yet. */
  recipientId: string;
};

// The Executive Report in the Memoranda: built by code on the backend as of a date, with the
// ACTUAL % from the SWA and the same letter head as the memoranda; previewed here and downloaded
// as DOCX or PDF.
export default function ProjectExecutiveReport({ projectId, today, recipientId }: Props) {
  const router = useRouter();
  const [asOf, setAsOf] = useState(today);
  const [report, setReport] = useState<ExecutiveReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function generate() {
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(executiveReportUrl(projectId, asOf, recipientId || undefined), undefined, "The Executive Report could not be generated.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    const parsed = parseExecutiveReport(response.data);
    if (!parsed) return setError("The Executive Report could not be read. Try again.");
    setReport(parsed);
  }

  return (
    <div className="pd-memo-choice pd-exec">
      <h3>{EXECUTIVE_REPORT_TITLE}</h3>
      <p className="pd-card-note">
        Planned against actual accomplishment, with the actual taken from the Statement of Work Accomplished (SWA), the cost
        accomplished, the work groups and the activities needing attention. Download it as DOCX or PDF.
      </p>
      <label>
        As of
        <input type="date" value={asOf} max={today} onChange={(event) => setAsOf(event.target.value)} disabled={busy} />
      </label>
      <button type="button" className="pd-small-button" onClick={() => void generate()} disabled={busy || !asOf}>
        {busy ? "Generating…" : "Generate"}
      </button>
      {error && <p className="pd-location-error" role="alert">{error}</p>}
      {report && <ExecutivePreview report={report} />}
    </div>
  );
}

function ExecutivePreview({ report }: { report: ExecutiveReport }) {
  const document = executiveReportDocument(report);
  return (
    <div className="pd-exec-preview" aria-label={`${EXECUTIVE_REPORT_TITLE} as of ${longDate(report.as_of)}`}>
      <p className="pd-memo-meta">{report.subject}</p>
      <dl className="pd-exec-figures">
        <div><dt>Planned</dt><dd>{pct(report.progress.planned_percent)}</dd></div>
        <div><dt>Actual (SWA)</dt><dd>{pct(report.progress.actual_percent)}</dd></div>
        <div><dt>Slippage</dt><dd>{report.progress.status ? signedPct(report.progress.slippage) : "—"}</dd></div>
        <div><dt>Status</dt><dd>{statusText(report)}</dd></div>
        <div><dt>Cost to date (SWA)</dt><dd>{money(report.financial.cost_to_date)}</dd></div>
        <div><dt>Time elapsed</dt><dd>{pct(report.contract.percent_time_elapsed)}</dd></div>
      </dl>
      <p className="pd-card-note">{executiveSummary(report)}</p>
      {report.attention.length > 0 && (
        <p className="pd-card-note">
          {report.attention.length} {report.attention.length === 1 ? "activity needs" : "activities need"} attention: {report.attention.slice(0, 3).map((activity) => activity.code).join(", ")}
          {report.attention.length > 3 ? "…" : ""}
        </p>
      )}
      <DownloadButtons document={document} docxName={executiveReportFileName(report, "docx")} pdfName={executiveReportFileName(report, "pdf")} />
    </div>
  );
}

type DownloadProps = { document: DocModel | (() => DocModel); docxName: string; pdfName: string };

/** "Download DOCX" and "Download PDF" of a document (built when clicked). */
export function DownloadButtons({ document, docxName, pdfName }: DownloadProps) {
  const model = () => (typeof document === "function" ? document() : document);
  return (
    <span className="pd-exec-downloads">
      <button type="button" className="pd-small-button" onClick={() => downloadDocx(model(), docxName)}>Download DOCX</button>
      <button type="button" className="pd-small-button" onClick={() => downloadPdf(model(), pdfName)}>Download PDF</button>
    </span>
  );
}
