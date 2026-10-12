"use client";

import { CONCERNS, FORM_SIGNATORIES, statusMarked } from "@/lib/forms/definitions";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import type { Extracted } from "@/lib/forms/extracted";
import { formatMoney } from "@/lib/forms/format";
import type { FormProject, WeeklyData } from "@/lib/forms/form-data";
import { calendarDaysInclusive, formatLongDate } from "@/lib/forms/schedule";
import FormDocument from "./FormDocument";
import type { ReviewItem } from "./FormDocument";
import { FillBox, SignatoryName, TemplatePage, Value } from "./FormView";

// Weekly Accomplishment Report (SD-ECO-ECO-009, Rev. 00): the official pages with values
// in the form's own cells (points, page 612 x 936).

const W = 612;
const H = 936;
const BULLET_TOPS = [328.9, 342.6, 356.2, 369.9];
const CONCERN_ROWS: [number, number][] = [[407.5, 432.5], [432.5, 460.5], [460.5, 485.5], [485.5, 511.5]];

function reviewItems(data: WeeklyData): ReviewItem[] {
  const items: ReviewItem[] = [];
  const add = (label: string, field: Extracted) => {
    if (field.confidence < REVIEW_THRESHOLD) items.push({ label, confidence: field.confidence });
  };
  add("WAR No.", data.warNo);
  add("Reporting period from", data.periodFrom);
  add("Reporting period to", data.periodTo);
  data.accomplishments.forEach((line, index) => add(`Major accomplishment ${index + 1}`, line));
  for (const [label, value] of Object.entries(data.concerns)) add(label.replace(":", ""), value);
  return items;
}

/** PROJECT DETAILS values, shared with the Monthly Progress Report (same table, other rows). */
export function ProjectDetailValues({ project, rows, valueX, rightX, boxes }: { project: FormProject; rows: number[]; valueX: [number, number]; rightX: [number, number]; boxes: [number, number, number, number][] }) {
  const fromProject = "From the project";
  const [r0, r1, r2, r3, r4, r5, r6] = rows; // row lines: ID, Title, Location, Cost, Contractor, Contract ID, end
  return (
    <>
      <Value box={[valueX[0], r0, 549, r1]} field={project.projectId} title={fromProject} />
      <Value box={[valueX[0], r1, 549, r2]} field={project.title} title={fromProject} />
      <Value box={[valueX[0], r2, 549, r3]} field={project.location} title={fromProject} />
      <Value box={[valueX[0], r3, valueX[1], r4]} field={formatMoney(project.projectCost)} title={fromProject} />
      <Value box={[rightX[0], r3, rightX[1], r4]} field={formatLongDate(project.startDate)} title={fromProject} />
      <Value box={[valueX[0], r4, valueX[1], r5]} field={project.contractor} title={fromProject} />
      <Value box={[rightX[0], r4, rightX[1], r5]} field={formatLongDate(project.completionDate)} title={fromProject} />
      <Value box={[valueX[0], r5, valueX[1], r6]} field={project.contractId} title={fromProject} />
      <Value box={[rightX[0], r5, rightX[1], r6]} field={`${calendarDaysInclusive(project.startDate, project.completionDate)} C.D.`} title="Calculated" />
      {boxes.map((box, index) => <FillBox key={index} box={box} on={statusMarked(project.status, index)} />)}
    </>
  );
}

type Props = {
  /** Project values and the values extracted (OCR) from a scanned report. Without them the blank official form is shown. */
  extracted?: { project: FormProject; data: WeeklyData };
};

export default function WeeklyDocument({ extracted }: Props) {
  const data = extracted?.data;
  return (
    <FormDocument signatories={FORM_SIGNATORIES["weekly-report"]} hasData={extracted !== undefined} reviewItems={data ? reviewItems(data) : []}>
      <TemplatePage width={W} height={H} src="/forms/templates/weekly-1.png" label="Weekly Accomplishment Report, page 1 of 2">
        {extracted && <Page1Values {...extracted} />}
        <SignatoryName box={[71.5, 574, 210, 587.7]} role="siteEngineer" />
        <SignatoryName box={[323.5, 574, 462, 587.7]} role="piuHead" />
        <SignatoryName box={[71.5, 655.9, 210, 669.5]} role="ecoDirector" />
      </TemplatePage>

      <TemplatePage width={W} height={H} src="/forms/templates/weekly-2.png" label="Weekly Accomplishment Report, page 2 of 2">
        {data && <Value box={[500, 121.6, 541, 135]} field={data.warNo} align="center" />}
        <SignatoryName box={[71.5, 722.1, 210, 735.7]} role="siteEngineer" />
        <SignatoryName box={[323.5, 722.1, 462, 735.7]} role="piuHead" />
        <SignatoryName box={[71.5, 803.9, 210, 817.5]} role="ecoDirector" />
      </TemplatePage>
    </FormDocument>
  );
}

function Page1Values({ project, data }: { project: FormProject; data: WeeklyData }) {
  return (
    <>
      <Value box={[500, 135, 541, 148.5]} field={data.warNo} align="center" />
      <Value box={[280, 166.7, 350.5, 180]} field={data.periodFrom} align="center" size={8.5} />
      <Value box={[364, 166.7, 434.5, 180]} field={data.periodTo} align="center" size={8.5} />

      <ProjectDetailValues
        project={project}
        rows={[196.5, 210.5, 224.5, 239.5, 253.5, 267.5, 282.5]}
        valueX={[188, 314]}
        rightX={[441, 549]}
        boxes={[[193.6, 286.8, 200.9, 294.1], [322.6, 286.8, 329.9, 294.1], [446.4, 286.8, 453.6, 294.1]]}
      />

      {data.accomplishments.slice(0, BULLET_TOPS.length).map((line, index) => (
        <Value key={index} box={[108, BULLET_TOPS[index] - 2.5, 545, BULLET_TOPS[index] + 10]} field={line} size={8.5} />
      ))}
      {CONCERNS.weekly.map((label, index) => (
        <Value key={label} box={[194, CONCERN_ROWS[index][0], 548, CONCERN_ROWS[index][1]]} field={data.concerns[label]} size={8.5} wrap />
      ))}
    </>
  );
}
