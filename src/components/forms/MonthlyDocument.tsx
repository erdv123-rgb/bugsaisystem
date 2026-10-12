"use client";

import { CONCERNS, FORM_SIGNATORIES } from "@/lib/forms/definitions";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import type { Extracted } from "@/lib/forms/extracted";
import { formatMoney, formatPercent } from "@/lib/forms/format";
import { computeTimeElapsed } from "@/lib/forms/monthly";
import type { FormProject, MonthlyData, SwaData } from "@/lib/forms/form-data";
import { calendarDaysInclusive, formatLongDate } from "@/lib/forms/schedule";
import { computeSwa } from "@/lib/forms/swa";
import FormDocument from "./FormDocument";
import type { ReviewItem } from "./FormDocument";
import { PageNumber, SignatoryName, TemplatePage, Value } from "./FormView";
import SwaPages, { swaPageCount } from "./SwaPages";
import { ProjectDetailValues } from "./WeeklyDocument";

// Monthly Progress Report: page 1 (statement), the SWA page(s) and the photo page, on the
// official templates (points, portrait pages 612 x 936).

const W = 612;
const H = 936;
const STATEMENT_ROWS = [284.5, 298.5, 313.5, 327.5, 342.5, 356.5, 370.5, 385.5, 399.5, 413.5, 428.5, 442.5, 457.5, 471.5];
const CONCERN_ROWS: [number, number][] = [[513.5, 538.5], [538.5, 566.5], [566.5, 591.5], [591.5, 617.5]];

type MonthlyInput = { project: FormProject; data: MonthlyData; swa: SwaData };

function reviewItems({ data, swa }: MonthlyInput): ReviewItem[] {
  const items: ReviewItem[] = [];
  const add = (label: string, field: Extracted) => {
    if (field.confidence < REVIEW_THRESHOLD) items.push({ label, confidence: field.confidence });
  };
  add("MPR No.", data.mprNo);
  add("Revised Contract Amount", data.revisedContractAmount);
  for (const [label, value] of Object.entries(data.concerns)) add(label.replace(":", ""), value);
  for (const [itemNo, confidence] of Object.entries(swa.lowConfidence)) {
    if (confidence < REVIEW_THRESHOLD) items.push({ label: `SWA item ${itemNo}, quantity this period`, confidence });
  }
  return items;
}

type Props = {
  /** Project values, the values extracted (OCR) from a scanned report and the period's SWA. Without them the blank official form is shown. */
  extracted?: MonthlyInput;
};

export default function MonthlyDocument({ extracted }: Props) {
  const total = swaPageCount("monthly", extracted?.swa.rows) + 2;

  return (
    <FormDocument signatories={FORM_SIGNATORIES["monthly-report"]} hasData={extracted !== undefined} reviewItems={extracted ? reviewItems(extracted) : []}>
      <TemplatePage width={W} height={H} src="/forms/templates/monthly-1.png" label={`Monthly Progress Report, page 1 of ${total}`}>
        {extracted && <Page1Values {...extracted} />}
        <SignatoryName box={[71.5, 672.6, 210, 686.2]} role="siteEngineer" />
        <SignatoryName box={[323.5, 672.6, 462, 686.2]} role="piuHead" />
        <SignatoryName box={[71.5, 754.4, 210, 768.1]} role="ecoDirector" />
        <SignatoryName box={[323.5, 754.4, 462, 768.1]} role="vpAdminFinance" />
        <SignatoryName box={[71.5, 836.3, 210, 849.9]} role="president" />
        <PageNumber box={[440, 886.2, 540, 898.5]} text={`Page 1 of ${total}`} />
      </TemplatePage>

      <SwaPages variant="monthly" extracted={extracted && { project: extracted.project, data: extracted.swa }} pageNumbering={{ first: 2, total }} />

      <TemplatePage width={W} height={H} src="/forms/templates/monthly-3.png" label={`Monthly Progress Report, page ${total} of ${total}`}>
        <SignatoryName box={[71.5, 613.5, 210, 627.1]} role="siteEngineer" />
        <SignatoryName box={[323.5, 613.5, 462, 627.1]} role="piuHead" />
        <SignatoryName box={[71.5, 695.3, 210, 709]} role="ecoDirector" />
        <SignatoryName box={[323.5, 695.3, 462, 709]} role="vpAdminFinance" />
        <SignatoryName box={[71.5, 774.4, 210, 788.1]} role="president" />
        <PageNumber box={[440, 886.2, 540, 898.5]} text={`Page ${total} of ${total}`} />
      </TemplatePage>
    </FormDocument>
  );
}

function Page1Values({ project, data, swa }: MonthlyInput) {
  const actualPercent = computeSwa(swa.rows).totals.percent.toDate;
  const time = computeTimeElapsed({
    effectivityDate: project.startDate,
    originalContractDays: calendarDaysInclusive(project.startDate, project.completionDate),
    extensionDays: data.extensionDays,
    suspensionDays: data.suspensionDays,
    asOfDate: data.asOfDate,
    plannedPercent: data.plannedPercent,
    actualPercent,
  });
  const calculated = "Calculated";

  // Statement of Time Elapsed and Work Accomplished, in the printed order. The printed
  // dashes fill the middle column, so values go in the empty right-hand column.
  const statement: (Extracted | string)[] = [
    formatMoney(project.projectCost),
    data.revisedContractAmount,
    formatLongDate(project.startDate),
    `${data.suspensionDays} C.D.`,
    `${data.extensionDays} C.D.`,
    `${time.revisedContractDays} C.D.`,
    formatLongDate(time.originalExpiryDate),
    formatLongDate(time.revisedExpiryDate),
    `${time.contractTimeElapsed} C.D.`,
    `${time.calendarDaysElapsed} C.D.`,
    formatPercent(time.percentTimeElapsed),
    formatPercent(data.plannedPercent),
    formatPercent(time.slippage),
  ];

  return (
    <>
      <Value box={[500, 100.8, 541, 114]} field={data.mprNo} align="center" />
      <Value box={[321, 132.2, 391.5, 145.5]} field={formatLongDate(data.asOfDate)} align="center" size={8.5} />
      <ProjectDetailValues
        project={project}
        rows={[160.5, 174.5, 188.5, 203.5, 217.5, 232.5, 246.5]}
        valueX={[188, 322]}
        rightX={[453, 549]}
        boxes={[[193.6, 251, 200.9, 258.2], [330.9, 251, 338.1, 258.2], [459.1, 251, 466.4, 258.2]]}
      />
      {statement.map((field, index) => (
        <Value key={index} box={[404, STATEMENT_ROWS[index], 547, STATEMENT_ROWS[index + 1]]} field={field} title={typeof field === "string" ? calculated : undefined} />
      ))}
      <Value box={[324, 471.5, 547, 485.5]} field={data.remarks} wrap size={8.5} />
      {CONCERNS.monthly.map((label, index) => (
        <Value key={label} box={[194, CONCERN_ROWS[index][0], 548, CONCERN_ROWS[index][1]]} field={data.concerns[label]} size={8.5} wrap />
      ))}
    </>
  );
}
