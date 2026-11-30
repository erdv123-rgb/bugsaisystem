import Link from "next/link";
import { formatProjectDate } from "@/lib/project-home";
import { SCHEDULE_SOURCE_LABELS, scheduleSetupUrl } from "@/lib/project-activities";
import type { ScheduleSource } from "@/lib/project-activities";
import { BLANK_SHEET, periodWidth, segment, sheetHasActual, sheetLines, sheetMoney, sheetPercent, workDayNote } from "@/lib/progress-sheet";
import type { ProgressSheet, SheetResource } from "@/lib/progress-sheet";
import "@/styles/dashboards/project-activities.css";
import "@/styles/dashboards/pert-cpm-progress.css";

type Props = {
  projectId: string;
  sheet: ProgressSheet | { error: string };
  /** A manager, with the original PERT-CPM file uploaded: Schedule setup is offered while no schedule could be read from it. */
  canSetUp: boolean;
};

// Why the sheet is still empty. The schedule is read from the baseline when it is uploaded;
// Schedule setup is only for a baseline it could not be read from.
function emptyMessage(sheet: ProgressSheet, canSetUp: boolean): string {
  if (!sheet.has_baseline) return "No PERT-CPM baseline yet. Its schedule is read automatically when the manager uploads the PERT-CPM Excel (.xlsx) or CSV file.";
  const problem = sheet.schedule_problem ?? "No schedule has been read from the baseline file yet.";
  return `${problem} ${canSetUp ? "Import the schedule on Schedule setup." : "The manager imports it on Schedule setup."}`;
}

const TITLE = "Activities: planned vs. actual (PERT-CPM)";
const ITEM_HEADERS = ["Item No.", "Work Description", "Unit", "Quantity", "Discounted Unit Cost", "Discounted Contract Amount", "wt%", "No. of Days"];

// The activities part of the Progress section (ProjectProgress), in the layout of the official
// PERT-CPM sheet: the baseline's item table
// with its planned bars per period (PLANNED), the ACTUAL from the uploaded SWAs as encoded, the
// PLANNED and ACTUAL accomplishment rows per period, and, as site records, the work days from
// verified daily logbooks drawn over the bars and their manpower and equipment. Every number
// comes from the backend (services/progress_sheet.py); periods after the latest SWA stay blank. Before a
// schedule exists the blank form is shown (the project's calendar months, empty rows).
export default function PertCpmProgress({ projectId, sheet, canSetUp }: Props) {
  if ("error" in sheet) {
    return (
      <section aria-label={TITLE}>
        <h3 className="pg-part-title">{TITLE}</h3>
        <p className="pd-card-empty">{sheet.error}</p>
      </section>
    );
  }

  const blank = !sheet.available;
  // Before the first SWA: "—" under each item and blank ACTUAL rows, not 0%.
  const recorded = sheetHasActual(sheet);
  const actualValues = (values: (number | null)[] | null) => (recorded ? values : null);
  const { periods } = sheet;
  const span = ITEM_HEADERS.length;
  const periodCells = () => periods.map((period) => <td key={period.label} />);
  const percentRow = (label: string, values: (number | null)[], className = "") => (
    <tr className={className}>
      <th scope="row" colSpan={span - 1} className="ps-label">{label}</th>
      <td />
      {periods.map((_, index) => <td key={index} className="ps-num">{sheetPercent(values[index] ?? null)}</td>)}
    </tr>
  );
  const moneyRow = (label: string, values: (number | null)[] | null, className = "") => (
    <tr className={className}>
      <th scope="row" colSpan={span - 1} className="ps-label">{label}</th>
      <td />
      {periods.map((_, index) => <td key={index} className="ps-num">{values ? sheetMoney(values[index] ?? null) : ""}</td>)}
    </tr>
  );
  const blankRows = (count: number, prefix: string) =>
    Array.from({ length: count }, (_, index) => (
      <tr key={`${prefix}-${index}`} className="ps-blank">
        <td className="ps-sticky ps-item" /><td className="ps-sticky ps-desc" />
        {ITEM_HEADERS.slice(2).map((header) => <td key={header} />)}
        {periodCells()}
      </tr>
    ));
  const resourceBlock = (title: string, countLabel: string, rows: SheetResource[], blankCount: number) => (
    <>
      <tr className="ps-block-head">
        <th scope="colgroup" colSpan={span} className="ps-label">{title} <small>({countLabel}: average per verified logbook day, from verified daily logbooks)</small></th>
        {periodCells()}
      </tr>
      {blank ? blankRows(blankCount, title) : rows.length === 0 ? (
        <tr><td colSpan={span} className="ps-muted">None recorded on verified logbooks.</td>{periodCells()}</tr>
      ) : rows.map((row, index) => (
        <tr key={row.name}>
          <td className="ps-num ps-sticky ps-item">{index + 1}</td>
          <th scope="row" className="ps-sticky ps-desc">{row.name.toUpperCase()}</th>
          <td colSpan={span - 2} />
          {row.periods.map((value, p) => <td key={p} className="ps-num">{value === null ? "" : value}</td>)}
        </tr>
      ))}
    </>
  );
  const setup = blank && canSetUp && sheet.has_baseline && (
    <Link className="pa-button-link" href={scheduleSetupUrl(projectId)}>Set up schedule</Link>
  );

  return (
    <section className="ps" aria-label={TITLE}>
      <div className="pd-card-head"><h3 className="pg-part-title">{TITLE}</h3>{setup}</div>
      <div className="ps-head">
        <p>Name of Project : <strong>{sheet.project_name.toUpperCase()}</strong></p>
        <p>Location : <strong>{sheet.location}</strong></p>
        <p>DURATION : <strong>{sheet.duration_days} CALENDAR DAYS</strong> ({formatProjectDate(sheet.project_start)} – {formatProjectDate(sheet.project_end)})</p>
      </div>
      {blank ? (
        <p className="pd-card-empty">{emptyMessage(sheet, canSetUp)} The form below fills in from the schedule and the verified daily logbooks.</p>
      ) : (
        <>
          <p className="pd-card-note">
            Planned: the baseline PERT-CPM.{" "}
            {sheet.schedule_source && sheet.schedule_source in SCHEDULE_SOURCE_LABELS ? `${SCHEDULE_SOURCE_LABELS[sheet.schedule_source as ScheduleSource]} ` : ""}
            Periods: {sheet.periods_from_file ? "the period headers of the file's bar chart." : "calendar months from the project start (the file has no bar chart periods)."}{" "}
            Actual: the uploaded SWA as encoded by the Manager{sheet.latest_swa_date ? ` (latest ${formatProjectDate(sheet.latest_swa_date)})` : " (none uploaded yet)"}: each item&apos;s %
            on the latest SWA, held until the next one. Periods after the latest SWA are left blank. The work days of verified daily logbooks
            ({sheet.verified_logbooks} verified{sheet.latest_verified_date ? `, latest ${formatProjectDate(sheet.latest_verified_date)}` : ""}) are site records and earn no progress.
          </p>
          <ul className="ps-legend" aria-label="Legend">
            <li><i className="ps-key ps-key-planned" aria-hidden="true" /> Planned bar</li>
            <li><i className="ps-key ps-key-critical" aria-hidden="true" /> Planned bar, critical path</li>
            <li><i className="ps-key ps-key-actual" aria-hidden="true" /> Work day from a verified logbook (site record)</li>
          </ul>
        </>
      )}

      <div className="ps-scroll" tabIndex={0} role="region" aria-label="PERT-CPM progress sheet (scrolls sideways)">
        <table className="ps-table">
          <colgroup>
            <col className="ps-col-item" /><col className="ps-col-desc" /><col className="ps-col-unit" /><col className="ps-col-num" />
            <col className="ps-col-money" /><col className="ps-col-money" /><col className="ps-col-num" /><col className="ps-col-days" />
            {periods.map((period) => <col key={period.label} style={{ width: `${periodWidth(period)}px` }} />)}
          </colgroup>
          <thead>
            <tr>
              {ITEM_HEADERS.map((header, index) => (
                <th key={header} scope="col" rowSpan={2} className={index < 2 ? `ps-sticky ${index === 0 ? "ps-item" : "ps-desc"}` : undefined}>{header}</th>
              ))}
              <th scope="colgroup" colSpan={Math.max(periods.length, 1)} className="ps-days-head">{sheet.duration_days} CALENDAR DAYS</th>
            </tr>
            <tr>{periods.map((period) => <th key={period.label} scope="col" className="ps-period">{period.label}</th>)}</tr>
          </thead>
          <tbody>
            {blank && blankRows(BLANK_SHEET.rows, "item")}
            {sheetLines(sheet.rows).map((line, index) => {
              if (line.kind === "group") {
                return (
                  <tr key={`group-${index}`} className="ps-group">
                    <th scope="rowgroup" colSpan={span} className="ps-label">{line.label}</th>
                    {periodCells()}
                  </tr>
                );
              }
              const row = line.row;
              return (
                <tr key={row.code} className={row.late_critical ? "ps-late" : undefined}>
                  <td className="ps-sticky ps-item">{row.item_no ?? row.code}</td>
                  <th scope="row" className="ps-sticky ps-desc">
                    <details>
                      <summary>
                        {row.description}
                        {row.late_critical && <strong className="ps-flag"> ▲ late critical</strong>}
                        {recorded ? (
                          <span className="ps-muted"> · actual {sheetPercent(row.actual_percent)}, {row.work_days.length} work {row.work_days.length === 1 ? "day" : "days"}</span>
                        ) : (
                          <span className="ps-muted"> · —</span>
                        )}
                      </summary>
                      <div className="ps-days">
                        <p><em>Actual from the uploaded SWA; the work days below are site records.</em> Planned {formatProjectDate(row.planned_start)} – {formatProjectDate(row.planned_finish)}.</p>
                        {row.completed_on && <p>100% on the SWA as of {formatProjectDate(row.completed_on)}.</p>}
                        {row.work_days.length === 0 ? (
                          <p className="ps-muted">No approved logbook line yet.</p>
                        ) : (
                          <ul>
                            {row.work_days.map((day) => (
                              <li key={day.log_date}>
                                <strong>{formatProjectDate(day.log_date)}</strong>: {workDayNote(day)}
                                {day.lines.length > 0 && <span className="ps-muted"> — approved {day.lines.length === 1 ? "line" : "lines"}: {day.lines.map((text) => `“${text}”`).join(", ")}</span>}
                              </li>
                            ))}
                          </ul>
                        )}
                        {!sheet.shows_logbook_lines && row.work_days.length > 0 && <p className="ps-muted">The logbook lines themselves are shown to the site engineer and the manager.</p>}
                      </div>
                    </details>
                  </th>
                  <td>{row.unit ?? ""}</td>
                  <td className="ps-num">{row.quantity === null ? "" : row.quantity.toLocaleString("en-US", { maximumFractionDigits: 3 })}</td>
                  <td className="ps-num">{sheetMoney(row.unit_cost)}</td>
                  <td className="ps-num">{sheetMoney(row.amount)}</td>
                  <td className="ps-num">{sheetPercent(row.weight_percent)}</td>
                  <td className="ps-num">{row.duration_days}</td>
                  {periods.map((period, p) => {
                    const bar = segment(row.start_day, row.end_day, period);
                    const planned = row.planned_periods[p] ?? 0;
                    const actual = row.actual_periods[p] ?? null;
                    return (
                      <td key={period.label} className="ps-cell">
                        {bar && <span className={`ps-bar${row.is_critical ? " ps-bar-critical" : ""}`} style={bar} title={`${row.description}: planned ${formatProjectDate(row.planned_start)} – ${formatProjectDate(row.planned_finish)}`} />}
                        {row.work_days.filter((day) => day.day >= period.start_day && day.day < period.end_day).map((day) => {
                          const tick = segment(day.day, day.day + 1, period);
                          return tick && <span key={day.log_date} className="ps-tick" style={tick} title={`${formatProjectDate(day.log_date)}: ${workDayNote(day)}`} />;
                        })}
                        {(planned > 0 || (actual !== null && actual > 0)) && (
                          <span className="ps-cell-text">
                            {planned > 0 && <span>{sheetPercent(planned)}</span>}
                            {actual !== null && actual > 0 && <span className="ps-actual-text">act. {sheetPercent(actual)}</span>}
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
          <tbody className="ps-summary">
            <tr className="ps-total">
              <th scope="row" colSpan={span - 3} className="ps-label">TOTAL COST</th>
              <td className="ps-num" colSpan={2}>{sheetMoney(sheet.total_cost)}</td>
              <td />
              {periodCells()}
            </tr>
            {percentRow("PLANNED · Percent Planned Accomplishment", sheet.planned_percent, "ps-planned")}
            {percentRow("PLANNED · Percent Cumulative Planned Accomplishment", sheet.planned_cumulative, "ps-planned")}
            {moneyRow("PLANNED · Planned Accomplishment", sheet.planned_amount, "ps-planned")}
            {moneyRow("PLANNED · Cumulative Planned Accomplishment", sheet.planned_amount_cumulative, "ps-planned")}
            {percentRow("ACTUAL · Percent Actual Accomplishment", actualValues(sheet.actual_percent) ?? [], "ps-actual")}
            {percentRow("ACTUAL · Percent Cumulative Actual Accomplishment", actualValues(sheet.actual_cumulative) ?? [], "ps-actual")}
            {moneyRow("ACTUAL · Actual Accomplishment", actualValues(sheet.actual_amount), "ps-actual")}
            {moneyRow("ACTUAL · Cumulative Actual Accomplishment", actualValues(sheet.actual_amount_cumulative), "ps-actual")}
            <tr className="ps-muted-row">
              <th scope="row" colSpan={span} className="ps-label">Verified daily logbooks in the period</th>
              {periods.map((_, index) => <td key={index} className="ps-num">{sheet.logbook_days[index] ?? ""}</td>)}
            </tr>
            {resourceBlock("MANPOWER", "No. of personnel", sheet.manpower, BLANK_SHEET.manpower)}
            {resourceBlock("EQUIPMENT", "No. of equipment", sheet.equipment, BLANK_SHEET.equipment)}
          </tbody>
        </table>
      </div>
      {sheet.weighting === "duration" && <p className="pd-card-note">Not every activity has an amount, so the activities are weighted by duration and the accomplishment is shown in percent only.</p>}
    </section>
  );
}
