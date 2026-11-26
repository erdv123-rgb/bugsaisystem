"use client";

import { Fragment, useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { CONCERNS, FORM_SIGNATORIES } from "@/lib/forms/definitions";
import type { FormProject } from "@/lib/forms/form-data";
import { formatLongDate } from "@/lib/forms/schedule";
import { fitCells } from "@/lib/forms/weekly";
import type { WeeklyLine } from "@/lib/forms/weekly";
import { contractChangePayload, contractInputs, monthlyContractUrl, monthlyProject, parseMonthlyReport, statementTexts } from "@/lib/monthly-reports";
import type { ContractInputs, MonthlyReportContent } from "@/lib/monthly-reports";
import ContinuationSheet from "./ContinuationSheet";
import FormDocument from "./FormDocument";
import { PageNumber, Placed, SignatoryName, TemplatePage, Value } from "./FormView";
import { ProjectDetailValues } from "./WeeklyDocument";

// Monthly Progress Report: page 1 (statement) and the photo page, on the
// official templates (points, portrait pages 612 x 936). A generated report's values were all
// computed by the backend (services/monthly_reports.py); this only places them. Concerns that do
// not fit their row go to a continuation sheet after page 1. The manager edits the three contract
// values in their statement cells (inputs on screen only; the saved values print); Save sends them
// and the backend computes the statement again.

const W = 612;
const H = 936;
// Planned, Actual and Slippage are rows 11-13; everything below the Actual row (added to the
// template) sits one row (14 pt) lower than on the original form.
const STATEMENT_ROWS = [284.5, 298.5, 313.5, 327.5, 342.5, 356.5, 370.5, 385.5, 399.5, 413.5, 428.5, 442.5, 457.5, 471.5, 485.5];
const CONCERN_ROWS: [number, number][] = [[527.5, 552.5], [552.5, 580.5], [580.5, 605.5], [605.5, 631.5]];
const CONCERN_X: [number, number] = [194, 548];
const CONCERN_PAD = 2;

/** The statement rows the manager edits (index in the printed order), with their input. */
const CONTRACT_ROWS: { row: number; key: keyof ContractInputs; label: string; placeholder: string; inputMode: "decimal" | "numeric" }[] = [
  { row: 1, key: "amount", label: "Revised Contract Amount", placeholder: "Original amount", inputMode: "decimal" },
  { row: 3, key: "suspension", label: "Shutdown Time due to Suspension (days)", placeholder: "0", inputMode: "numeric" },
  { row: 4, key: "extension", label: "Approved Contract Time Extensions (days)", placeholder: "0", inputMode: "numeric" },
];

type ContractEditor = { inputs: ContractInputs; onChange: (key: keyof ContractInputs, value: string) => void; busy: boolean };

type Props = {
  /** A generated report's saved values. Without them the blank official form is shown. */
  report?: MonthlyReportContent;
  /** The saved report the manager may enter the contract values on (others only view). */
  edit?: { projectId: string; reportId: string };
};

/** The concern rows' items (Issues/ Risk, Constraints, Mitigation; the Remarks row stays blank) fitted to their cells. */
function concernCells(report: MonthlyReportContent) {
  const items = CONCERNS.monthly.map((label, index) => (index < 3 ? (report.concerns[label] ?? []).map((item) => item.text) : []));
  return { items, fitted: fitCells(items, CONCERN_ROWS.map(([top, bottom]) => bottom - top), CONCERN_X[1] - CONCERN_X[0]) };
}

export default function MonthlyDocument({ report: saved, edit }: Props) {
  const router = useRouter();
  const [report, setReport] = useState(saved);
  const [inputs, setInputs] = useState<ContractInputs | null>(saved ? contractInputs(saved.statement) : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const editor: ContractEditor | undefined = edit && inputs
    ? { inputs, busy, onChange: (key, value) => { setInputs({ ...inputs, [key]: value }); setDone(false); } }
    : undefined;

  async function saveContract() {
    if (!edit || !inputs) return;
    const checked = contractChangePayload(inputs.amount, inputs.suspension, inputs.extension);
    if (!checked.ok) return setError(checked.message);
    setBusy(true);
    setError("");
    setDone(false);
    const response = await requestJson<unknown>(
      monthlyContractUrl(edit.projectId, edit.reportId),
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(checked.payload) },
      "The contract values could not be saved.",
    );
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    const updated = parseMonthlyReport(response.data);
    if (!updated) return setError("The contract values were saved, but the report could not be read. Reload the page.");
    setReport(updated.content);
    setInputs(contractInputs(updated.content.statement));
    setDone(true);
  }

  // No SWA pages: the manager uploads the official SWA (Excel), and its total is the statement's
  // Actual Accomplishment. The report is the statement page, the concerns' continuation sheet (if
  // needed) and the photo page.
  const concerns = report ? concernCells(report) : null;
  const continuation = concerns !== null && concerns.fitted.continued.length > 0;
  const total = 2 + (continuation ? 1 : 0);
  const project = report ? monthlyProject(report) : null;

  return (
    <>
      {editor && (
        <section className="doc-contract no-print" aria-label="Contract values">
          <p>
            <b>Contract values.</b> Edit Revised Contract Amount (blank = the original amount), Shutdown Time due to Suspension and
            Approved Contract Time Extensions (days; 0 = None) in the statement below, then Save. The revised contract time, expiry date
            and time elapsed are computed again, and the next reports start from these values.
          </p>
          <button type="button" onClick={() => void saveContract()} disabled={busy}>{busy ? "Saving…" : "Save"}</button>
          {error && <p className="doc-contract-error" role="alert">{error}</p>}
          {done && !error && <p role="status">Saved. The statement was computed again.</p>}
        </section>
      )}
      <FormDocument signatories={FORM_SIGNATORIES["monthly-report"]} hasData={report !== undefined} reviewable={false} reviewItems={[]}>
        <TemplatePage width={W} height={H} src="/forms/templates/monthly-1.png" label={`Monthly Progress Report, page 1 of ${total}`}>
          {report && project && concerns && <Page1Values report={report} project={project} lines={concerns.fitted.lines} fontSize={concerns.fitted.mode.rowFont} lineHeight={concerns.fitted.mode.rowLine} editor={editor} />}
          <SignatoryName box={[71.5, 686.6, 210, 700.2]} role="siteEngineer" />
          <SignatoryName box={[323.5, 686.6, 462, 700.2]} role="piuHead" />
          <SignatoryName box={[71.5, 768.4, 210, 782.1]} role="ecoDirector" />
          <SignatoryName box={[323.5, 768.4, 462, 782.1]} role="vpAdminFinance" />
          <SignatoryName box={[71.5, 850.3, 210, 863.9]} role="president" />
          <PageNumber box={[440, 886.2, 540, 898.5]} text={`Page 1 of ${total}`} />
        </TemplatePage>

        {report && concerns && continuation && (
          <ContinuationSheet
            title="MONTHLY PROGRESS REPORT"
            subtitle={`MPR No. ${report.mpr_no} · Reporting period as of ${formatLongDate(report.as_of)}`}
            sections={concerns.fitted.continued.map(({ section, items }) => ({
              title: CONCERNS.monthly[section].replace(":", ""),
              items: items.map((index) => concerns.items[section][index]),
            }))}
            pageNumber={2}
            total={total}
          />
        )}

        <TemplatePage width={W} height={H} src="/forms/templates/monthly-3.png" label={`Monthly Progress Report, page ${total} of ${total}`}>
          <SignatoryName box={[71.5, 613.5, 210, 627.1]} role="siteEngineer" />
          <SignatoryName box={[323.5, 613.5, 462, 627.1]} role="piuHead" />
          <SignatoryName box={[71.5, 695.3, 210, 709]} role="ecoDirector" />
          <SignatoryName box={[323.5, 695.3, 462, 709]} role="vpAdminFinance" />
          <SignatoryName box={[71.5, 774.4, 210, 788.1]} role="president" />
          <PageNumber box={[440, 886.2, 540, 898.5]} text={`Page ${total} of ${total}`} />
        </TemplatePage>
      </FormDocument>
    </>
  );
}

type Page1Props = { report: MonthlyReportContent; project: FormProject; lines: WeeklyLine[][]; fontSize: number; lineHeight: number; editor?: ContractEditor };

function Page1Values({ report, project, lines, fontSize, lineHeight, editor }: Page1Props) {
  const { rows, remarks } = statementTexts(report.statement, formatLongDate);
  const calculated = "Calculated";
  return (
    <>
      <Value box={[500, 100.8, 541, 114]} field={String(report.mpr_no)} align="center" />
      <Value box={[321, 132.2, 391.5, 145.5]} field={formatLongDate(report.as_of)} align="center" size={8.5} />
      <ProjectDetailValues
        project={project}
        rows={[160.5, 174.5, 188.5, 203.5, 217.5, 232.5, 246.5]}
        valueX={[188, 322]}
        rightX={[453, 549]}
        boxes={[[193.6, 251, 200.9, 258.2], [330.9, 251, 338.1, 258.2], [459.1, 251, 466.4, 258.2]]}
      />
      {/* Statement of Time Elapsed and Work Accomplished, in the printed order. The printed
          dashes fill the middle column, so values go in the empty right-hand column. */}
      {rows.map((text, index) => {
        const box: [number, number, number, number] = [404, STATEMENT_ROWS[index], 547, STATEMENT_ROWS[index + 1]];
        const input = editor && CONTRACT_ROWS.find((item) => item.row === index);
        if (!editor || !input) return <Value key={index} box={box} field={text} title={calculated} />;
        // The manager's input on screen; the saved value when printing.
        return (
          <Fragment key={index}>
            <Placed box={box} className="tpl-edit no-print">
              <input
                aria-label={input.label}
                value={editor.inputs[input.key]}
                onChange={(event) => editor.onChange(input.key, event.target.value)}
                inputMode={input.inputMode}
                placeholder={input.placeholder}
                disabled={editor.busy}
              />
            </Placed>
            <div className="tpl-print-only"><Value box={box} field={text} /></div>
          </Fragment>
        );
      })}
      <Value box={[324, 485.5, 547, 499.5]} field={remarks} size={8.5} title={calculated} />
      {lines.map((cell, row) => cell.map((line, index) => {
        const top = CONCERN_ROWS[row][0] + CONCERN_PAD + index * lineHeight;
        return (
          <Value key={`${row}-${index}`} box={[CONCERN_X[0], top, CONCERN_X[1], top + lineHeight]} field={line.text} size={fontSize} />
        );
      }))}
    </>
  );
}
