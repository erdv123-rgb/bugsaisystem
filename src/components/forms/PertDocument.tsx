"use client";

import { FORM_SIGNATORIES } from "@/lib/forms/definitions";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import { formatMoney, formatPercent } from "@/lib/forms/format";
import type { FormProject, PertActivity, PertData, PertResource } from "@/lib/forms/form-data";
import { buildMonthlyPeriods, computeCpm, shareByPeriod } from "@/lib/forms/schedule";
import type { ActivityTiming, SchedulePeriod } from "@/lib/forms/schedule";
import FormDocument from "./FormDocument";
import { TemplatePage, useView } from "./FormView";

// PERT-CPM, drawn read-only in the layout of the official (contractor-prepared) sample on
// an A3 landscape page. There is no blank official template: rows, day columns and months
// depend on each project's schedule, so without a schedule the layout is shown with empty
// rows and no day columns or months.

const W = 1190.6;
const H = 841.7;
const LEFT = 40;
const COLS = [40, 80, 190, 210, 245, 295, 355, 385, 410]; // item table column lines
const HEADERS = ["Item No.", "Work Description", "Unit", "Quantity", "Discounted Unit Cost", "Discounted Contract Amount", "wt%", "No. of Days"];
const T0 = 410; // timeline start
const T1 = 1105; // timeline end (leaves room for the S-curve scale and END box)
const NET = { top: 80, bottom: 188 };
const TABLE_TOP = 194;
const HEAD_H = 26; // month band + day-number row
const ROW_H = 15.5;
const COLORS = { blue: "#0070c0", purple: "#7030a0", green: "#00b050", red: "#ff0000", orange: "#f4b183" };
const GROUP_COLORS = [COLORS.blue, COLORS.blue, COLORS.purple, COLORS.green];

// Empty rows of the blank layout (no schedule yet).
const BLANK = { rows: 18, manpower: 6, equipment: 4 };

type Row = { kind: "group"; label: string } | { kind: "item"; activity: PertActivity } | { kind: "blank" };

type Props = {
  /** Project values and the schedule read from the contractor's PERT-CPM. Without them the blank layout is shown. */
  extracted?: { project: FormProject; data: PertData };
};

export default function PertDocument({ extracted }: Props) {
  const activities = extracted?.data.activities ?? [];
  const reviewItems = Object.entries(extracted?.data.lowConfidence ?? {})
    .filter(([, confidence]) => confidence < REVIEW_THRESHOLD)
    .map(([code, confidence]) => ({ label: `Activity ${code} (${activities.find((a) => a.code === code)?.description}), No. of Days`, confidence }));

  return (
    <FormDocument signatories={FORM_SIGNATORIES["pert-cpm"]} hasData={extracted !== undefined} reviewItems={reviewItems}>
      <TemplatePage width={W} height={H} label="PERT-CPM, page 1 of 1">
        <PertSheet extracted={extracted} />
      </TemplatePage>
    </FormDocument>
  );
}

// The review markers and signatory names come from FormDocument.
function PertSheet({ extracted }: Props) {
  const { showReview, names } = useView();
  const project = extracted?.project;
  const activities = extracted?.data.activities ?? [];
  const lowConfidence = extracted?.data.lowConfidence ?? {};
  const manpower = extracted?.data.manpower ?? [];
  const equipment = extracted?.data.equipment ?? [];
  const cpm = computeCpm(activities.map((activity) => ({ id: activity.code, duration: activity.duration, predecessors: activity.predecessors })));
  if (!cpm.ok) return null;
  const duration = cpm.projectDuration;
  const periods = project && duration > 0 ? buildMonthlyPeriods(project.startDate, duration) : [];
  const dayW = duration > 0 ? (T1 - T0) / duration : 0;
  const x = (day: number) => T0 + day * dayW;
  const totalCost = activities.reduce((sum, a) => sum + a.quantity * a.unitCost, 0);
  const groups = [...new Set(activities.map((a) => a.group))];

  const rows: Row[] = [];
  for (const activity of activities) {
    const previous = rows.findLast((row) => row.kind === "item");
    if (!previous || (previous.kind === "item" && previous.activity.group !== activity.group)) rows.push({ kind: "group", label: activity.group });
    rows.push({ kind: "item", activity });
  }
  if (rows.length === 0) rows.push(...Array.from({ length: BLANK.rows }, (): Row => ({ kind: "blank" })));
  const rowsTop = TABLE_TOP + HEAD_H;
  const rowsBottom = rowsTop + rows.length * ROW_H;

  const weightOf = (a: PertActivity) => (totalCost > 0 ? ((a.quantity * a.unitCost) / totalCost) * 100 : 0);
  const allocation = (a: PertActivity) => shareByPeriod(cpm.timings[a.code].es, a.duration, periods).map((share) => share * weightOf(a));
  const periodPercent = periods.map((_, index) => activities.reduce((sum, a) => sum + allocation(a)[index], 0));
  const cumulative = periodPercent.reduce<number[]>((list, value) => [...list, (list.at(-1) ?? 0) + value], []);

  const manpowerRows = extracted ? manpower.length : BLANK.manpower;
  const equipmentRows = extracted ? equipment.length : BLANK.equipment;
  const summaryTop = rowsBottom + 12;
  const resourcesTop = summaryTop + 8 * 10 + 14;
  const equipmentTop = resourcesTop + (manpowerRows + 1) * 9 + 4;
  const signaturesTop = equipmentTop + (equipmentRows + 1) * 9 + 22;

  return (
    <svg className="tpl-svg pert-sheet" viewBox={`0 0 ${W} ${H}`} aria-label="PERT-CPM">
      {/* Header */}
      <g className="pert-head">
        <text x={LEFT} y={34}>Name of Project : {project ? project.title.toUpperCase() : ""}</text>
        <text x={LEFT} y={48}>Location : {project ? project.location : ""}</text>
        <text x={LEFT} y={62}>DURATION : {project ? `${duration} CALENDAR DAYS` : ""}</text>
        {project && <text x={T1} y={44} textAnchor="end" className="pert-contractor">{project.contractor.toUpperCase()}</text>}
      </g>

      {activities.length > 0 && <Network activities={activities} timings={cpm.timings} x={x} />}

      {/* Item table and bar chart */}
      <g className="pert-grid">
        <rect x={LEFT} y={TABLE_TOP} width={T1 - LEFT} height={rowsBottom - TABLE_TOP} fill="none" />
        {COLS.map((cx) => <line key={cx} x1={cx} y1={TABLE_TOP} x2={cx} y2={rowsTop} />)}
        {/* Column lines through item rows only: group rows (PART ...) span the full width. */}
        {rows.map((row, index) => (row.kind !== "group" ? COLS.slice(1).map((cx) => <line key={`${index}-${cx}`} x1={cx} y1={rowsTop + index * ROW_H} x2={cx} y2={rowsTop + (index + 1) * ROW_H} />) : <line key={`${index}-t0`} x1={T0} y1={rowsTop + index * ROW_H} x2={T0} y2={rowsTop + (index + 1) * ROW_H} />))}
        <line x1={T0} y1={TABLE_TOP + 13} x2={T1} y2={TABLE_TOP + 13} />
        <line x1={LEFT} y1={rowsTop} x2={T1} y2={rowsTop} />
        {rows.map((_, index) => <line key={index} x1={LEFT} y1={rowsTop + (index + 1) * ROW_H} x2={T1} y2={rowsTop + (index + 1) * ROW_H} />)}
      </g>
      <DayHeader periods={periods} x={x} top={TABLE_TOP} duration={duration} dayW={dayW} />
      <g className="pert-col-head">
        {HEADERS.map((header, index) => (
          <foreignObject key={header} x={COLS[index]} y={TABLE_TOP} width={COLS[index + 1] - COLS[index]} height={HEAD_H}>
            <div className="pert-cell pert-cell--head">{header}</div>
          </foreignObject>
        ))}
      </g>
      <DayGrid x={x} top={rowsTop} bottom={rowsBottom} duration={duration} />

      {rows.map((row, index) => {
        if (row.kind === "blank") return null;
        const y = rowsTop + index * ROW_H;
        if (row.kind === "group") return <text key={index} x={LEFT + 3} y={y + 10} className="pert-text pert-text--bold">{row.label}</text>;
        const a = row.activity;
        const timing = cpm.timings[a.code];
        const color = timing.critical ? COLORS.red : GROUP_COLORS[groups.indexOf(a.group) % GROUP_COLORS.length];
        const low = lowConfidence[a.code];
        const review = showReview && low !== undefined && low < REVIEW_THRESHOLD;
        const values = [a.itemNo, a.description, a.unit, a.quantity.toLocaleString("en-US", { minimumFractionDigits: 2 }), formatMoney(a.unitCost), formatMoney(a.quantity * a.unitCost), formatPercent(weightOf(a)), String(a.duration)];
        const shares = allocation(a);
        return (
          <g key={a.code}>
            {review && <rect x={COLS[7]} y={y} width={COLS[8] - COLS[7]} height={ROW_H} className="pert-review"><title>{`Needs review: read with ${Math.round(low * 100)}% confidence`}</title></rect>}
            {values.map((value, column) => (
              <text key={column} x={column === 0 ? COLS[0] + 3 : (COLS[column] + COLS[column + 1]) / 2} y={y + 10} textAnchor={column === 0 ? "start" : "middle"} className="pert-text">
                {column === 1 && value.length > 30 ? `${value.slice(0, 29)}…` : value}
              </text>
            ))}
            <rect x={x(timing.es)} y={y + 2} width={Math.max(a.duration * dayW, 1.5)} height={ROW_H - 4} fill={color}>
              <title>{`${a.description}: day ${timing.es + 1} to ${timing.ef}${timing.critical ? " (critical path)" : ""}`}</title>
            </rect>
            {periods.map((period, p) => {
              const from = Math.max(timing.es, period.startDay);
              const to = Math.min(timing.ef, period.endDay);
              if ((to - from) * dayW < 26 || shares[p] <= 0) return null;
              return <text key={p} x={x((from + to) / 2)} y={y + 10} textAnchor="middle" className="pert-bar-text">{formatPercent(shares[p])}</text>;
            })}
          </g>
        );
      })}

      {periods.length > 0 && <SCurve periods={periods} cumulative={cumulative} x={x} top={rowsTop} bottom={rowsBottom} />}

      <Summary top={summaryTop} periods={periods} x={x} periodPercent={periodPercent} cumulative={cumulative} totalCost={totalCost} showData={extracted !== undefined} />
      <Resources top={resourcesTop} title="Manpower" countLabel="NO. OF PERSONNEL" items={manpower} rows={manpowerRows} x={x} duration={duration} dayW={dayW} />
      <Resources top={equipmentTop} title="Equipment" countLabel="No. of Equipments" items={equipment} rows={equipmentRows} x={x} duration={duration} dayW={dayW} />
      <Signatures top={signaturesTop} names={names} contractor={project ? project.contractor : ""} />
    </svg>
  );
}

function DayHeader({ periods, x, top, duration, dayW }: { periods: SchedulePeriod[]; x: (day: number) => number; top: number; duration: number; dayW: number }) {
  return (
    <g>
      {periods.map((period) => (
        <g key={period.label}>
          <line x1={x(period.startDay)} y1={top} x2={x(period.startDay)} y2={top + 13} className="pert-line" />
          <text x={x((period.startDay + period.endDay) / 2)} y={top + 9.5} textAnchor="middle" className="pert-text pert-text--month">{period.label}</text>
        </g>
      ))}
      <rect x={T0} y={top + 13} width={T1 - T0} height={13} fill={COLORS.green} />
      {Array.from({ length: Math.floor(duration / 2) }, (_, index) => (index + 1) * 2).map((day) => (
        <g key={day}>
          <line x1={x(day)} y1={top + 13} x2={x(day)} y2={top + 26} className="pert-line pert-line--light" />
          {dayW * 2 >= 6 && <text x={x(day - 1)} y={top + 21.5} textAnchor="middle" className="pert-day">{day}</text>}
        </g>
      ))}
    </g>
  );
}

function DayGrid({ x, top, bottom, duration }: { x: (day: number) => number; top: number; bottom: number; duration: number }) {
  return (
    <g className="pert-daygrid">
      {Array.from({ length: Math.floor(duration / 2) }, (_, index) => (index + 1) * 2).map((day) => <line key={day} x1={x(day)} y1={top} x2={x(day)} y2={bottom} />)}
    </g>
  );
}

function Network({ activities, timings, x }: { activities: PertActivity[]; timings: Record<string, ActivityTiming>; x: (day: number) => number }) {
  const groups = [...new Set(activities.map((a) => a.group))];
  const ordered = [...activities].sort((a, b) => timings[a.code].es - timings[b.code].es || timings[b.code].ef - timings[a.code].ef);
  const laneEnds: number[] = [];
  const lane: Record<string, number> = {};
  for (const a of ordered) {
    let index = laneEnds.findIndex((end) => end <= timings[a.code].es);
    if (index === -1) index = laneEnds.length;
    laneEnds[index] = timings[a.code].ef;
    lane[a.code] = index;
  }
  const laneH = Math.min(26, (NET.bottom - NET.top - 14) / Math.max(laneEnds.length, 1));
  const y = (code: string) => NET.top + 14 + lane[code] * laneH;
  const lastX = Math.max(...activities.map((a) => x(timings[a.code].ef)));

  return (
    <g className="pert-network">
      <rect x={T0 - 62} y={(NET.top + NET.bottom) / 2 - 11} width={50} height={22} fill={COLORS.green} />
      <text x={T0 - 37} y={(NET.top + NET.bottom) / 2 + 3.5} textAnchor="middle" className="pert-box-text">START</text>
      {activities.flatMap((a) => a.predecessors.map((p) => (
        <polyline key={`${p}-${a.code}`} points={`${x(timings[p].ef)},${y(p)} ${x(timings[a.code].es)},${y(p)} ${x(timings[a.code].es)},${y(a.code)}`} className="pert-dependency" />
      )))}
      {activities.map((a) => {
        const t = timings[a.code];
        const color = t.critical ? COLORS.red : GROUP_COLORS[groups.indexOf(a.group) % GROUP_COLORS.length];
        const x1 = x(t.es);
        const x2 = x(t.ef);
        const ly = y(a.code);
        const maxChars = Math.max(6, Math.floor((x2 - x1) / 3.6));
        const label = a.description.toUpperCase();
        return (
          <g key={a.code}>
            <line x1={x1} y1={ly} x2={x2 - 5} y2={ly} stroke={color} strokeWidth={1.2} />
            <polygon points={`${x2 - 5},${ly - 2.5} ${x2},${ly} ${x2 - 5},${ly + 2.5}`} fill={color} />
            <circle cx={x1} cy={ly} r={3.2} fill={color} />
            <text x={(x1 + x2) / 2} y={ly - 3.5} textAnchor="middle" className="pert-net-label">{label.length > maxChars ? `${label.slice(0, maxChars - 1)}…` : label}</text>
            <rect x={(x1 + x2) / 2 - 5} y={ly + 2} width={10} height={6.5} fill={COLORS.orange} stroke="#c55a11" strokeWidth={0.3} />
            <text x={(x1 + x2) / 2} y={ly + 7} textAnchor="middle" className="pert-net-days">{a.duration}</text>
          </g>
        );
      })}
      <rect x={lastX + 8} y={(NET.top + NET.bottom) / 2 - 11} width={44} height={22} fill={COLORS.green} />
      <text x={lastX + 30} y={(NET.top + NET.bottom) / 2 - 1} textAnchor="middle" className="pert-box-text pert-box-text--small">END / TURN</text>
      <text x={lastX + 30} y={(NET.top + NET.bottom) / 2 + 6} textAnchor="middle" className="pert-box-text pert-box-text--small">OVER</text>
    </g>
  );
}

function SCurve({ periods, cumulative, x, top, bottom }: { periods: SchedulePeriod[]; cumulative: number[]; x: (day: number) => number; top: number; bottom: number }) {
  const y = (percent: number) => bottom - (bottom - top) * (percent / 100);
  const points = [[x(0), y(0)], ...periods.map((period, index) => [x(period.endDay), y(cumulative[index])])];
  return (
    <g className="pert-scurve">
      <polyline points={points.map(([px, py]) => `${px},${py}`).join(" ")} />
      {points.slice(1).map(([px, py], index) => <circle key={index} cx={px} cy={py} r={2.6}><title>{`Cumulative planned: ${formatPercent(cumulative[index])}`}</title></circle>)}
      <line x1={T1 + 8} y1={top} x2={T1 + 8} y2={bottom} className="pert-axis" />
      {Array.from({ length: 11 }, (_, index) => index * 10).map((percent) => <text key={percent} x={T1 + 12} y={y(percent) + 2.5} className="pert-axis-text">{percent}</text>)}
    </g>
  );
}

function Summary({ top, periods, x, periodPercent, cumulative, totalCost, showData }: { top: number; periods: SchedulePeriod[]; x: (day: number) => number; periodPercent: number[]; cumulative: number[]; totalCost: number; showData: boolean }) {
  const amount = (percent: number) => formatMoney((percent / 100) * totalCost);
  // Labels as printed on the official sample (including its spelling).
  const planned: [string, (i: number) => string, "middle" | "end"][] = [
    ["Percent Planned Accomplishment", (i) => formatPercent(periodPercent[i]), "middle"],
    ["Percent Commulative Planned Accomplishment", (i) => formatPercent(cumulative[i]), "middle"],
    ["Planned Accomplishment", (i) => amount(periodPercent[i]), "end"],
    ["Commulative Planned Accomplishment", (i) => amount(cumulative[i]), "end"],
  ];
  const actual = ["Percent Actual Accomplishment", "Percent Commulative Actual Accomplishment", "Actual Accomplishment", "Commulative Actual Accomplsihment"];
  const rowH = 10;
  const blockTop = top + 10;
  return (
    <g>
      <rect x={LEFT} y={top} width={T1 - LEFT} height={10 + 8 * rowH + 11} className="pert-box" />
      <text x={COLS[1] + 3} y={top + 7.2} className="pert-text pert-text--bold">TOTAL COST</text>
      {showData && <text x={COLS[7] - 3} y={top + 7.2} textAnchor="end" className="pert-text pert-text--bold">{formatMoney(totalCost)}</text>}
      <line x1={LEFT} y1={blockTop} x2={T1} y2={blockTop} className="pert-line" />
      <rect x={LEFT} y={blockTop} width={COLS[2] - LEFT} height={4 * rowH} fill={COLORS.blue} />
      <text x={(LEFT + COLS[2]) / 2} y={blockTop + 2 * rowH + 3} textAnchor="middle" className="pert-block-text">PLANNED</text>
      <rect x={LEFT} y={blockTop + 4 * rowH} width={COLS[2] - LEFT} height={4 * rowH} fill={COLORS.red} />
      <text x={(LEFT + COLS[2]) / 2} y={blockTop + 6 * rowH + 3} textAnchor="middle" className="pert-block-text">ACTUAL</text>
      {[...planned.map((p) => p[0]), ...actual].map((label, index) => (
        <g key={label}>
          <line x1={COLS[2]} y1={blockTop + (index + 1) * rowH} x2={T1} y2={blockTop + (index + 1) * rowH} className="pert-line pert-line--light" />
          <text x={COLS[2] + 3} y={blockTop + index * rowH + 7.2} className="pert-text pert-text--bold">{label}</text>
        </g>
      ))}
      <line x1={T0} y1={top} x2={T0} y2={blockTop + 8 * rowH + 11} className="pert-line" />
      {periods.map((period, p) => (
        <g key={period.label}>
          <line x1={x(period.startDay)} y1={blockTop} x2={x(period.startDay)} y2={blockTop + 8 * rowH + 11} className="pert-line" />
          {showData && planned.map(([label, value, anchor], index) => (
            <text key={label} x={anchor === "middle" ? x((period.startDay + period.endDay) / 2) : x(period.endDay) - 3} y={blockTop + index * rowH + 7.2} textAnchor={anchor} className="pert-text">{value(p)}</text>
          ))}
          <text x={x((period.startDay + period.endDay) / 2)} y={blockTop + 8 * rowH + 8} textAnchor="middle" className="pert-text pert-text--month">{period.label}</text>
        </g>
      ))}
    </g>
  );
}

/** Manpower or equipment table: `rows` lines, with the items' values in the first ones (none on the blank layout). */
function Resources({ top, title, countLabel, items, rows, x, duration, dayW }: { top: number; title: string; countLabel: string; items: PertResource[]; rows: number; x: (day: number) => number; duration: number; dayW: number }) {
  const rowH = 9;
  const cols = [LEFT, 80, 250, 330, T0];
  const bottom = top + (rows + 1) * rowH;
  return (
    <g>
      <rect x={LEFT} y={top} width={T1 - LEFT} height={rowH} fill={COLORS.green} />
      {["ITEM", title, countLabel, "NO. OF CALENDAR DAYS"].map((label, index) => (
        <text key={label} x={(cols[index] + cols[index + 1]) / 2} y={top + 6.4} textAnchor="middle" className="pert-text pert-text--bold">{label}</text>
      ))}
      {Array.from({ length: Math.floor(duration / 2) }, (_, index) => (index + 1) * 2).map((day) => (
        <g key={day}>
          <line x1={x(day)} y1={top} x2={x(day)} y2={bottom} className="pert-line pert-line--light" />
          {dayW * 2 >= 6 && <text x={x(day - 1)} y={top + 6.2} textAnchor="middle" className="pert-day">{day}</text>}
        </g>
      ))}
      <rect x={LEFT} y={top} width={T1 - LEFT} height={bottom - top} className="pert-box" />
      {cols.map((cx) => <line key={cx} x1={cx} y1={top} x2={cx} y2={bottom} className="pert-line" />)}
      {Array.from({ length: rows }, (_, index) => {
        const y = top + (index + 1) * rowH;
        const item = items[index];
        return (
          <g key={index}>
            <line x1={LEFT} y1={y + rowH} x2={T1} y2={y + rowH} className="pert-line pert-line--light" />
            {item && (
              <>
                <text x={(cols[0] + cols[1]) / 2} y={y + 6.4} textAnchor="middle" className="pert-text">{index + 1}</text>
                <text x={(cols[1] + cols[2]) / 2} y={y + 6.4} textAnchor="middle" className="pert-text pert-text--bold">{item.name.toUpperCase()}</text>
                <text x={(cols[2] + cols[3]) / 2} y={y + 6.4} textAnchor="middle" className="pert-text">{item.count}</text>
                <text x={(cols[3] + cols[4]) / 2} y={y + 6.4} textAnchor="middle" className="pert-text">{item.days}</text>
                <rect x={x(item.startDay)} y={y + 1} width={Math.max(0, Math.min(item.days, duration - item.startDay)) * dayW} height={rowH - 2} fill={COLORS.blue} />
              </>
            )}
          </g>
        );
      })}
    </g>
  );
}

function Signatures({ top, names, contractor }: { top: number; names: Record<string, string>; contractor: string }) {
  const blocks = [
    { action: "Submitted By:", role: "contractorPresident", lines: ["President", contractor] },
    { action: "Checked and Reviewed by:", role: "piuHead", lines: ["Head, ECO", "Project Implementing Unit"] },
    { action: "Checked and Reviewed by:", role: "ecoDirector", lines: ["Director", "Engineering and Construction Office"] },
    { action: "Recommending Approval:", role: "vpAdminFinance", lines: ["Vice President for Administration and", "Finance"] },
    { action: "Approved by:", role: "president", lines: ["University President"] },
  ];
  const step = (T1 - LEFT) / blocks.length;
  return (
    <g className="pert-signatures">
      {blocks.map((block, index) => {
        const cx = LEFT + step * (index + 0.5);
        const name = names[block.role]?.trim();
        return (
          <g key={index}>
            <text x={cx} y={top} textAnchor="middle" className="pert-sign-action">{block.action}</text>
            {name ? <text x={cx} y={top + 22} textAnchor="middle" className="pert-sign-name">{name.toUpperCase()}</text> : <line x1={cx - 55} y1={top + 23} x2={cx + 55} y2={top + 23} className="pert-line" />}
            {block.lines.map((line, i) => <text key={i} x={cx} y={top + 32 + i * 8.5} textAnchor="middle" className="pert-sign-title">{line}</text>)}
          </g>
        );
      })}
    </g>
  );
}
