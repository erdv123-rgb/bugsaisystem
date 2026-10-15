"use client";

import { ACTIVITY_CATEGORY_PAIRS, CONCERNS, EQUIPMENT_LEFT, EQUIPMENT_RIGHT, EQUIPMENT_STATUS_MARK, FORM_SIGNATORIES, MANPOWER_LEFT, MANPOWER_RIGHT, VISITOR_GENDERS, WEATHER_CONDITIONS } from "@/lib/forms/definitions";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import type { Extracted } from "@/lib/forms/extracted";
import type { ExtractedEquipment, FormProject, LogbookData } from "@/lib/forms/form-data";
import FormDocument from "./FormDocument";
import type { ReviewItem } from "./FormDocument";
import { Mark, Placed, SignatoryName, TemplatePage, useView, Value } from "./FormView";

// Daily Construction Logbook Sheet (SD-ECO-ECO-008, Rev. 00). The pages are the official
// form; positions below are the form's own cells, in points (page 612 x 936).

const W = 612;
const H = 936;

// Row lines of the printed tables (from the official PDF).
const MANPOWER_ROWS = [413.5, 427.5, 442.5, 456.5, 471.5, 485.5, 500.5, 515.5, 529.5, 544.5, 558.5, 573.5];
const EQUIPMENT_ROWS = [654.5, 668.5, 683.5, 697.5, 712.5, 726.5, 741.5, 755.5, 770.5, 784.5, 799.5, 813.5, 828.5, 843.5, 857.5];
const ACTIVITY_BANDS = [
  [118.5, 130.5, 142.5, 154.5, 165.5, 177.5, 189.5],
  [189.5, 201.5, 213.5, 224.5, 236.5, 248.5, 260.5],
  [260.5, 272.5, 283.5, 295.5, 307.5, 319.5, 331.5],
  [331.5, 342.5, 354.5, 366.5, 378.5, 390.5],
];
const ACTIVITY_COLUMNS: [number, number][] = [[139.5, 299], [365.5, 556]];
const VISITOR_ROWS = [452.5, 467.5, 482.5, 497.5, 512.5, 527.5, 541.5, 556.5, 571.5, 586.5, 601.5, 616.5, 631.5, 646.5, 660.5, 675.5];
const VISITOR_GENDER_COLUMNS: [number, number][] = [[363.5, 390.5], [390.5, 423.5], [423.5, 451.5], [451.5, 491.5]];
const CONCERN_ROWS: [number, number][] = [[703.5, 717.5], [717.5, 745.5], [745.5, 760.5], [760.5, 774.5]];

// Weather clock (official image): centre and ring radii in points.
const CLOCK = { cx: 474.25, cy: 261.6, inner: 20.3, middle: 44.8, outer: 67.6 };

function reviewItems(data: LogbookData): ReviewItem[] {
  const items: ReviewItem[] = [];
  const add = (label: string, field: Extracted | undefined) => {
    if (field && field.confidence < REVIEW_THRESHOLD) items.push({ label, confidence: field.confidence });
  };
  add("CL No.", data.clNo);
  add("Date", data.date);
  if (data.weatherUnread) items.push({ label: "Weather (the clock could not be read automatically)", confidence: 0 });
  for (const [slot, confidence] of Object.entries(data.weatherConfidence)) {
    if (confidence < REVIEW_THRESHOLD) items.push({ label: `Weather, ${slotLabel(slot)}`, confidence });
  }
  for (const [role, count] of Object.entries(data.manpower)) add(`Manpower, ${role}`, count);
  for (const [name, row] of Object.entries(data.equipment)) {
    add(`Equipment, ${name} (status)`, row.status);
    add(`Equipment, ${name} (no. of units)`, row.units);
  }
  (data.equipmentOthers ?? []).forEach((row, index) => {
    add(`Equipment, others row ${index + 1}`, row.name);
    add(`Equipment, others row ${index + 1} (status)`, row.status);
    add(`Equipment, others row ${index + 1} (no. of units)`, row.units);
  });
  for (const [category, lines] of Object.entries(data.activities)) lines.forEach((line, index) => add(`${category}, line ${index + 1}`, line));
  for (const [label, value] of Object.entries(data.concerns)) add(label.replace(":", ""), value);
  return items;
}

function slotLabel(slot: string): string {
  const [period, hour] = slot.split("-");
  const from = Number(hour) === 0 ? 12 : Number(hour);
  return `${period === "am" ? "A.M." : "P.M."} ${from}:00-${Number(hour) + 1}:00`;
}

type Props = {
  /** Project values and the values extracted (OCR) from a scanned logbook. Without them the blank official form is shown. */
  extracted?: { project: FormProject; data: LogbookData };
};

export default function LogbookDocument({ extracted }: Props) {
  return (
    <FormDocument signatories={FORM_SIGNATORIES["daily-logbook"]} hasData={extracted !== undefined} reviewItems={extracted ? reviewItems(extracted.data) : []}>
      <TemplatePage width={W} height={H} src="/forms/templates/logbook-1.png" label="Daily Construction Logbook Sheet, page 1 of 2">
        {extracted && <Page1Values {...extracted} />}
      </TemplatePage>

      <TemplatePage width={W} height={H} src="/forms/templates/logbook-2.png" label="Daily Construction Logbook Sheet, page 2 of 2">
        {extracted && <Page2Values data={extracted.data} />}
        <SignatoryName box={[71.5, 827.5, 232, 841.5]} role="siteEngineer" />
      </TemplatePage>
    </FormDocument>
  );
}

function Page1Values({ project, data }: { project: FormProject; data: LogbookData }) {
  return (
    <>
      <Value box={[500, 100.5, 541, 113.5]} field={data.clNo} align="center" />
      <Value box={[141, 163.5, 375, 181.5]} field={project.projectId} title="From the project" />
      <Value box={[141, 181.5, 375, 199.5]} field={project.title} title="From the project" />
      <Value box={[141, 199.5, 375, 215.5]} field={data.date} />

      <WeatherOverlay data={data} />

      {MANPOWER_LEFT.map((role, index) => (
        <Value key={role} box={[250.5, MANPOWER_ROWS[index], 307.5, MANPOWER_ROWS[index + 1]]} field={data.manpower[role]} align="center" />
      ))}
      {MANPOWER_RIGHT.map((role, index) => (
        <Value key={role} box={[495.5, MANPOWER_ROWS[index], 555.5, MANPOWER_ROWS[index + 1]]} field={data.manpower[role]} align="center" />
      ))}
      {data.manpowerOthers.slice(0, 2).map((other, index) => {
        const row = MANPOWER_RIGHT.length + index; // "Others (Specify):" and the blank row below it
        return (
          <span key={index}>
            <Value box={[index === 0 ? 381 : 310, MANPOWER_ROWS[row], 494, MANPOWER_ROWS[row + 1]]} field={other.name} />
            <Value box={[495.5, MANPOWER_ROWS[row], 555.5, MANPOWER_ROWS[row + 1]]} field={other.count} align="center" />
          </span>
        );
      })}

      {EQUIPMENT_LEFT.map((name, index) => (
        <EquipmentRow key={name} row={data.equipment[name]} top={EQUIPMENT_ROWS[index]} bottom={EQUIPMENT_ROWS[index + 1]} status={[72.5, 121.5]} units={[265.5, 308.5]} />
      ))}
      {EQUIPMENT_RIGHT.map((name, index) => (
        <EquipmentRow key={name} row={data.equipment[name]} top={EQUIPMENT_ROWS[index]} bottom={EQUIPMENT_ROWS[index + 1]} status={[308.5, 366.5]} units={[511.5, 556.5]} />
      ))}
      {(data.equipmentOthers ?? []).slice(0, EQUIPMENT_ROWS.length - 1 - EQUIPMENT_RIGHT.length).map((other, index) => {
        const row = EQUIPMENT_RIGHT.length + index; // "Others (Specify):" and the blank rows below it
        return (
          <span key={`other-${index}`}>
            <Value box={[index === 0 ? 440 : 368, EQUIPMENT_ROWS[row], 510, EQUIPMENT_ROWS[row + 1]]} field={other.name} size={8} />
            <EquipmentRow row={other} top={EQUIPMENT_ROWS[row]} bottom={EQUIPMENT_ROWS[row + 1]} status={[308.5, 366.5]} units={[511.5, 556.5]} />
          </span>
        );
      })}
    </>
  );
}

function Page2Values({ data }: { data: LogbookData }) {
  return (
    <>
      {ACTIVITY_CATEGORY_PAIRS.map((pair, block) =>
        pair.map((category, side) => {
          const bands = ACTIVITY_BANDS[block];
          const [x0, x1] = ACTIVITY_COLUMNS[side];
          return (data.activities[category] ?? []).slice(0, bands.length - 1).map((line, index) => (
            <Value key={`${category}-${index}`} box={[x0, bands[index] + 0.5, x1, bands[index + 1]]} field={line} size={8} />
          ));
        }),
      )}

      {data.visitors.slice(0, VISITOR_ROWS.length - 1).map((visitor, index) => {
        const [top, bottom] = [VISITOR_ROWS[index], VISITOR_ROWS[index + 1]];
        const genderIndex = VISITOR_GENDERS.indexOf(visitor.gender.value);
        return (
          <span key={index}>
            <Value box={[74, top, 210, bottom]} field={visitor.name} size={8} />
            <Value box={[212, top, 276, bottom]} field={visitor.position} size={8} />
            <Value box={[278, top, 363, bottom]} field={visitor.company} size={8} />
            {genderIndex >= 0 && <Mark box={[VISITOR_GENDER_COLUMNS[genderIndex][0], top, VISITOR_GENDER_COLUMNS[genderIndex][1], bottom]} field={visitor.gender} />}
          </span>
        );
      })}

      {CONCERNS.logbook.map((label, index) => (
        <Value key={label} box={[194, CONCERN_ROWS[index][0], 556, CONCERN_ROWS[index][1]]} field={data.concerns[label]} size={8.5} wrap />
      ))}
    </>
  );
}

function EquipmentRow({ row, top, bottom, status, units }: { row: ExtractedEquipment | undefined; top: number; bottom: number; status: [number, number]; units: [number, number] }) {
  if (!row) return null;
  const mark = EQUIPMENT_STATUS_MARK[row.status.value];
  return (
    <>
      {mark && <Mark box={[status[0], top, status[1], bottom]} field={row.status} symbol={mark} size={mark === "N/A" ? 8 : 10} />}
      <Value box={[units[0], top, units[1], bottom]} field={row.units} align="center" />
    </>
  );
}

// Colours the hour segments of the printed clock (outer ring A.M., inner ring P.M.) with
// the legend colours. Multiply blending keeps the printed rings and numbers visible.
function WeatherOverlay({ data }: { data: LogbookData }) {
  const view = useView();
  const colors = Object.fromEntries(WEATHER_CONDITIONS.map((condition) => [condition.key, condition.color]));
  const r = CLOCK.outer;
  const point = (radius: number, hour: number) => {
    const angle = (hour * Math.PI) / 6;
    return `${(radius * Math.sin(angle)).toFixed(2)} ${(-radius * Math.cos(angle)).toFixed(2)}`;
  };
  const sector = (inner: number, outer: number, hour: number) =>
    `M${point(outer, hour)} A${outer} ${outer} 0 0 1 ${point(outer, hour + 1)} L${point(inner, hour + 1)} A${inner} ${inner} 0 0 0 ${point(inner, hour)} Z`;

  return (
    <Placed box={[CLOCK.cx - r, CLOCK.cy - r, CLOCK.cx + r, CLOCK.cy + r]} className="tpl-weather">
      <svg viewBox={`${-r} ${-r} ${2 * r} ${2 * r}`} aria-label="Weather by hour">
        {Object.entries(data.weather).map(([slot, condition]) => {
          const [period, hour] = slot.split("-");
          const [inner, outer] = period === "am" ? [CLOCK.middle, CLOCK.outer] : [CLOCK.inner, CLOCK.middle];
          const confidence = data.weatherConfidence[slot] ?? 1;
          const review = view.showReview && confidence < REVIEW_THRESHOLD;
          return (
            <path key={slot} d={sector(inner, outer, Number(hour))} fill={colors[condition]} className={review ? "tpl-weather-review" : undefined}>
              <title>{`${slotLabel(slot)}: ${WEATHER_CONDITIONS.find((item) => item.key === condition)?.legend}${review ? " (needs review)" : ""}`}</title>
            </path>
          );
        })}
      </svg>
    </Placed>
  );
}
