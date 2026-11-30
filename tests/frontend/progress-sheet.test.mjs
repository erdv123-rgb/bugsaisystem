import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { curveGeometry } from "../../src/lib/progress.ts";
import { BLANK_SHEET, parseProgressSheet, periodWidth, segment, sheetHasActual, sheetLines, sheetMoney, sheetPercent, workDayNote } from "../../src/lib/progress-sheet.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

const row = (code, group, changes = {}) => ({
  code, item_no: code, work_group: group, description: `Activity ${code}`, unit: "l.s", quantity: 1, unit_cost: 100, amount: 100, weight_percent: 50,
  duration_days: 10, planned_start: "2026-03-20", planned_finish: "2026-03-29", start_day: 0, end_day: 10, is_critical: false, late_critical: false,
  actual_percent: 25, completed_on: null, planned_periods: [50, 0], actual_periods: [12.5, null], work_days: [], ...changes,
});
const SHEET = {
  available: true, project_name: "Gents Dormitory", location: "Butuan City", duration_days: 73, project_start: "2026-03-20", project_end: "2026-05-31",
  first_day: "2026-03-20", total_days: 73, weighting: "amount", latest_verified_date: "2026-04-30", verified_logbooks: 4, latest_swa_date: "2026-04-30", total_cost: 100000,
  periods_from_file: false, schedule_source: "import_bars", shows_logbook_lines: true,
  periods: [
    { label: "March 20 - April 30, 2026", start: "2026-03-20", end: "2026-04-30", start_day: 0, end_day: 42, has_actual: true },
    { label: "May 1 - 31, 2026", start: "2026-05-01", end: "2026-05-31", start_day: 42, end_day: 73, has_actual: false },
  ],
  rows: [row("A", "I GENERAL"), row("B", "II EARTHWORKS"), row("C", "II EARTHWORKS"), { code: 3 }],
  planned_percent: [72, 28], planned_cumulative: [72, 100], planned_amount: [72000, 28000], planned_amount_cumulative: [72000, 100000],
  actual_percent: [17, null], actual_cumulative: [17, null], actual_amount: [17000, null], actual_amount_cumulative: [17000, null],
  manpower: [{ name: "Laborer", periods: [8, null] }, { bad: true }], equipment: [], logbook_days: [4, 0],
};

describe("the PERT-CPM progress sheet (numbers from the backend)", () => {
  it("reads the backend's answer and keeps blank actual values blank", () => {
    const sheet = parseProgressSheet(SHEET);
    assert.equal(sheet.rows.length, 3);
    assert.deepEqual(sheet.actual_percent, [17, null]); // after the latest SWA: blank, not 0
    assert.equal(sheet.latest_swa_date, "2026-04-30");
    assert.deepEqual(sheet.actual_amount_cumulative, [17000, null]);
    assert.equal(sheet.manpower.length, 1);
    assert.equal(sheet.schedule_source, "import_bars");
    assert.equal(parseProgressSheet({ ...SHEET, planned_amount: null }).planned_amount, null); // weighted by duration
    assert.equal(parseProgressSheet({ available: false, project_name: "P" }).available, false);
    const unread = parseProgressSheet({ available: false, project_name: "P", has_baseline: true, schedule_problem: "PDF files cannot be imported." });
    assert.deepEqual([unread.has_baseline, unread.schedule_problem], [true, "PDF files cannot be imported."]);
    assert.deepEqual([sheet.has_baseline, sheet.schedule_problem], [false, null]); // absent: no baseline, no problem
    assert.equal(parseProgressSheet({ available: true }), null);
  });

  it("puts a group heading before each change of work group, as on the form", () => {
    const lines = sheetLines(parseProgressSheet(SHEET).rows);
    assert.deepEqual(lines.map((line) => (line.kind === "group" ? `# ${line.label}` : line.row.code)), ["# I GENERAL", "A", "# II EARTHWORKS", "B", "C"]);
  });

  it("places a bar or a work day inside a period cell by the backend's day offsets", () => {
    const [april, may] = SHEET.periods;
    assert.deepEqual(segment(0, 10, april), { left: "0%", width: "23.81%" });
    assert.deepEqual(segment(36, 56, april), { left: "85.714%", width: "14.286%" }); // the April part of a bar
    assert.deepEqual(segment(36, 56, may), { left: "0%", width: "45.161%" });
    assert.equal(segment(0, 10, may), null);
    assert.equal(periodWidth(april), 168);
    assert.equal(periodWidth({ start_day: 0, end_day: 3 }), 72); // a readable minimum
  });

  it("formats blank values as empty, not 0", () => {
    assert.equal(sheetPercent(null), "");
    assert.equal(sheetPercent(12.345), "12.35%");
    assert.equal(sheetMoney(null), "");
    assert.equal(sheetMoney(1234567.5), "1,234,567.50");
  });

  it("describes each work day as a site record, with no progress credit", () => {
    const day = { log_date: "2026-03-22", day: 2, heavy_rain_hours: 5, lines: [] };
    assert.equal(workDayNote(day), "worked; 5 of 10 working hours of heavy rain (site record)");
    assert.equal(workDayNote({ ...day, heavy_rain_hours: 0 }), "worked (site record)");
    assert.doesNotMatch(source("src/lib/progress-sheet.ts"), /credit|weather_factor/);
  });

  it("draws the official layout from the backend's numbers only", () => {
    const sheet = source("src/components/PertCpmProgress.tsx");
    for (const header of ["Item No.", "Work Description", "Unit", "Quantity", "Discounted Unit Cost", "Discounted Contract Amount", "wt%", "No. of Days"]) {
      assert.ok(sheet.includes(`"${header}"`), header);
    }
    for (const label of [
      "Percent Planned Accomplishment", "Percent Cumulative Planned Accomplishment", "PLANNED · Planned Accomplishment", "Cumulative Planned Accomplishment",
      "Percent Actual Accomplishment", "Percent Cumulative Actual Accomplishment", "ACTUAL · Actual Accomplishment", "Cumulative Actual Accomplishment",
      "TOTAL COST", "MANPOWER", "EQUIPMENT", "Name of Project", "Location", "DURATION",
    ]) {
      assert.ok(sheet.includes(label), label);
    }
    assert.match(sheet, /Actual from the uploaded SWA; the work days below are site records\./);
    assert.match(sheet, /Periods after the latest SWA are left blank\./);
    // No calculation of progress in the browser: no sums, no division of percentages.
    assert.doesNotMatch(sheet, /\.reduce\(|actual_percent \/|planned_percent \//);
    assert.match(sheet, /className="ps-scroll" tabIndex=\{0\} role="region"/); // scrolls sideways, by keyboard too
    const css = source("src/styles/dashboards/pert-cpm-progress.css");
    assert.match(css, /@media print/);
    assert.match(css, /@media \(prefers-color-scheme: dark\)/);
    assert.match(css, /--ps-paper: #ffffff;/); // the sheet sets its own paper and ink
  });

  it("shows no actual values before the first SWA, and everything once one exists", () => {
    const day = { log_date: "2026-03-22", day: 2, heavy_rain_hours: 0, lines: [] };
    // Approved logbook work days are site records: without an SWA there is still no actual.
    const none = parseProgressSheet({ ...SHEET, latest_swa_date: null, rows: [row("A", "I GENERAL", { actual_percent: 0, actual_periods: [null, null], work_days: [day] })] });
    assert.equal(sheetHasActual(none), false);
    assert.equal(sheetHasActual(parseProgressSheet({ ...SHEET, latest_swa_date: undefined })), false); // an older backend
    const one = parseProgressSheet({ ...SHEET, rows: [row("A", "I GENERAL"), row("B", "II EARTHWORKS", { actual_percent: 0 })] });
    assert.equal(sheetHasActual(one), true);
    const sheet = source("src/components/PertCpmProgress.tsx");
    assert.match(sheet, /const recorded = sheetHasActual\(sheet\);/);
    assert.match(sheet, /<span className="ps-muted"> · —<\/span>/); // "—" under each item, not "actual 0%, 0 work days"
    // The four ACTUAL rows stay blank (no values at all) until then.
    for (const field of ["actual_percent", "actual_cumulative"]) {
      assert.match(sheet, new RegExp(`actualValues\\(sheet\\.${field}\\) \\?\\? \\[\\]`), field);
    }
    for (const field of ["actual_amount", "actual_amount_cumulative"]) {
      assert.match(sheet, new RegExp(`moneyRow\\("ACTUAL · [^"]+", actualValues\\(sheet\\.${field}\\)`), field);
    }
    assert.match(sheet, /const actualValues = \(values: \(number \| null\)\[\] \| null\) => \(recorded \? values : null\);/);
  });

  it("shows the blank official form before a schedule exists, with the backend's calendar months", () => {
    assert.deepEqual(BLANK_SHEET, { rows: 18, manpower: 6, equipment: 4 }); // as on the blank PERT-CPM under Forms
    const sheet = source("src/components/PertCpmProgress.tsx");
    assert.match(sheet, /const blank = !sheet\.available;/);
    assert.match(sheet, /\{blank && blankRows\(BLANK_SHEET\.rows, "item"\)\}/);
    assert.match(sheet, /blank \? blankRows\(blankCount, title\)/); // empty MANPOWER and EQUIPMENT rows
    assert.match(sheet, /The form below fills in from the schedule and the verified daily logbooks\./);
    // Every summary row has one cell per period even while the backend sends no values yet.
    assert.match(sheet, /periods\.map\(\(_, index\) => <td key=\{index\} className="ps-num">\{sheetPercent\(values\[index\] \?\? null\)\}<\/td>\)/);
    assert.match(source("src/styles/dashboards/pert-cpm-progress.css"), /\.ps-blank td \{ height: 22px; \}/);
  });

  it("is the activities part of the one Progress section: figures, activities, then the S-curve", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /<ProjectProgress progress=\{progress\} projectId=\{project\.id\}>\s*<PertCpmProgress projectId=\{project\.id\} sheet=\{sheet\}[^>]*\/>\s*<\/ProjectProgress>/);
    assert.match(source("src/components/PertCpmProgress.tsx"), /const TITLE = "Activities: planned vs\. actual \(PERT-CPM\)";/);
    const section = source("src/components/ProjectProgress.tsx");
    const order = ["<Figures progress={ready} projectId={projectId} recorded={recorded} />", '<div className="pg-part">{children}</div>', "S-curve</h3>"].map((part) => section.indexOf(part));
    assert.ok(order.every((index) => index > 0), String(order));
    assert.deepEqual([...order].sort((a, b) => a - b), order);
    // The S-curve only from the backend's daily values; without them a message, never a placeholder chart.
    assert.match(section, /\{ready && ready\.curve\.length > 0 \? \(\s*<>\s*<ProgressCurve points=\{recorded \? ready\.curve : plannedOnly\(ready\.curve\)\} asOf=\{ready\.as_of\} \/>/);
    assert.match(section, /No S-curve yet\. It is drawn from the baseline PERT-CPM schedule and the uploaded SWAs/);
    assert.equal((section.match(/<section /g) ?? []).length, 1); // one section, not separate cards
    assert.match(source("src/lib/projects.ts"), /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/progress\/sheet`\)/);
  });
});

describe("the S-curve's actual line", () => {
  it("marks only the verified logbook dates, and has no point after the latest one", () => {
    const points = [
      { day: "2026-01-05", planned: 0, actual: 0, logbook: false },
      { day: "2026-01-06", planned: 50, actual: 25, logbook: true },
      { day: "2026-01-07", planned: 75, actual: 25, logbook: false },
      { day: "2026-01-08", planned: 100, actual: null, logbook: false },
    ];
    const geometry = curveGeometry(points, 300, 100);
    assert.deepEqual(geometry.logbooks, [[100, 75]]);
    assert.equal(geometry.lastActual, 2);
    assert.equal(geometry.actual, "0,100 100,75 200,75");
    assert.deepEqual(curveGeometry(points.map((point) => ({ ...point, actual: null })), 300, 100).logbooks, []);
  });
});
