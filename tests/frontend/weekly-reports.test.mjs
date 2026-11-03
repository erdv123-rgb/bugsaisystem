import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  BOX,
  CONCERN_ROWS,
  CONTENT_END,
  CONTINUED,
  FOOTER_TOP,
  imageSlices,
  layoutWeekly,
  MAX_EXTRA,
  MODES,
  shiftAt,
  wrapText,
} from "../../src/lib/forms/weekly.ts";
import {
  canGenerateWeeklyReports,
  canViewWeeklyReports,
  groupByWeek,
  parseReport,
  parseSummaries,
  parseWeeks,
  weeklyFormValues,
  weeklyReportPagePath,
  weeklyReportsUrl,
} from "../../src/lib/weekly-reports.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const exists = (path) => existsSync(new URL(`../../${path}`, import.meta.url));
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const REPORT_ID = "22222222-2222-4222-8222-222222222222";
const totalExtra = (layout) => layout.cuts.reduce((sum, cut) => sum + cut.extra, 0);
const accomplishment = (n) => `Reinforcing Steel (Deformed), Grade 40, activity number ${n} (C-${n})`;
const EMPTY_ROWS = [[], [], [], []];

describe("weekly report page 1 layout", () => {
  it("keeps the printed form when everything fits its four lines and rows", () => {
    const layout = layoutWeekly([accomplishment(1), accomplishment(2)], [["Afternoon rain."], [], [], ["Formworks (900): planned Apr 6, 2026 to Apr 9, 2026"]]);
    assert.equal(layout.mode.name, "normal");
    assert.deepEqual(layout.cuts, []);
    assert.deepEqual(layout.continued, []);
    assert.equal(layout.accomplishments.lines.length, 2);
    assert.deepEqual(imageSlices(layout).map((slice) => [slice.from, slice.y]), [[0, 0], [FOOTER_TOP, FOOTER_TOP]]);
  });

  it("opens the accomplishments box for more lines at the form's spacing, moving the rest down", () => {
    const layout = layoutWeekly(Array.from({ length: 10 }, (_, n) => accomplishment(n + 1)), EMPTY_ROWS);
    assert.equal(layout.mode.name, "normal");
    assert.equal(layout.accomplishments.lines.length, 10);
    const extra = 6 * BOX.printedPitch; // 4 printed lines, 6 more
    assert.equal(layout.cuts.length, 1);
    assert.ok(Math.abs(layout.cuts[0].extra - extra) < 1e-6);
    assert.equal(layout.cuts[0].strip, "box");
    assert.equal(shiftAt(layout, BOX.cut - 1), 0); // above the cut: unchanged
    assert.ok(Math.abs(shiftAt(layout, 574) - extra) < 1e-6); // the signatures move down
    const slices = imageSlices(layout);
    assert.deepEqual(slices.map((slice) => slice.from), [0, BOX.cut, FOOTER_TOP]);
    assert.ok(Math.abs(slices[1].y - (BOX.cut + extra)) < 1e-6);
    assert.equal(slices[1].to, CONTENT_END);
    assert.ok(slices[1].y + slices[1].to - slices[1].from <= FOOTER_TOP); // never over the footer
  });

  it("grows a concern row for a long look-ahead and wraps long items", () => {
    const lookAhead = Array.from({ length: 6 }, (_, n) => `Clearing and Grubbing (80${n}): planned Apr 3, 2026 to Apr 14, 2026`);
    const layout = layoutWeekly([accomplishment(1)], [[], [], [], lookAhead]);
    assert.equal(layout.rows[3].lines.length, 6);
    assert.ok(layout.rows[3].lines.every((line) => line.text.startsWith("• ")));
    assert.equal(layout.cuts.at(-1).at, CONCERN_ROWS[3].cut);
    assert.equal(layout.cuts.at(-1).strip, "row");
    const wrapped = wrapText("word ".repeat(60).trim(), 437, 8.5);
    assert.ok(wrapped.length > 1 && wrapped.every((line) => line.length <= Math.floor(437 / (8.5 * 0.56))));
  });

  it("uses the compact size before a continuation sheet, and never more than the blank space", () => {
    const compact = layoutWeekly(Array.from({ length: 19 }, (_, n) => accomplishment(n + 1)), EMPTY_ROWS);
    assert.equal(compact.mode.name, "compact");
    assert.deepEqual(compact.continued, []);
    assert.ok(totalExtra(compact) <= MAX_EXTRA);

    const overflow = layoutWeekly(Array.from({ length: 40 }, (_, n) => accomplishment(n + 1)), [["Afternoon rain."], [], [], ["Formworks (900)"]]);
    assert.equal(overflow.mode, MODES.at(-1));
    assert.ok(totalExtra(overflow) <= MAX_EXTRA);
    assert.equal(overflow.accomplishments.lines.at(-1).text, CONTINUED);
    const [continued] = overflow.continued;
    assert.equal(continued.section, 0);
    const shown = overflow.accomplishments.lines.filter((line) => line.item >= 0).length;
    assert.deepEqual(continued.items, Array.from({ length: 40 - shown }, (_, n) => shown + n)); // the rest, in order
    assert.equal(overflow.rows[0].lines[0].text, "Afternoon rain."); // later sections keep their own rows
  });
});

describe("weekly reports (roles, URLs, answers)", () => {
  it("lets only the manager generate; the manager, site engineer and contractor view", () => {
    assert.equal(canGenerateWeeklyReports("manager"), true);
    for (const role of ["site_engineer", "contractor", "admin", "pending"]) assert.equal(canGenerateWeeklyReports(role), false);
    for (const role of ["manager", "site_engineer", "contractor"]) assert.equal(canViewWeeklyReports(role), true);
    for (const role of ["admin", "pending"]) assert.equal(canViewWeeklyReports(role), false);
    assert.equal(weeklyReportsUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/weekly-reports`);
    assert.equal(weeklyReportsUrl(PROJECT_ID, "weeks"), `/api/projects/${PROJECT_ID}/weekly-reports/weeks`);
    assert.equal(weeklyReportPagePath(PROJECT_ID, REPORT_ID), `/dashboard/projects/${PROJECT_ID}/weekly-reports/${REPORT_ID}`);
  });

  it("reads the weeks, the history (grouped by week) and a report", () => {
    assert.deepEqual(parseWeeks([{ week_start: "2026-03-30", week_end: "2026-04-05", war_no: 2, logbook_days: 3 }, { week_start: 1 }]), [
      { week_start: "2026-03-30", week_end: "2026-04-05", war_no: 2, logbook_days: 3 },
    ]);
    assert.equal(parseWeeks({}), null);
    const summaries = parseSummaries([
      { id: "a", week_start: "2026-03-23", week_end: "2026-03-29", war_no: 1, created_by: "ana", created_at: "2026-11-02T01:00:00Z" },
      { id: "b", week_start: "2026-03-30", week_end: "2026-04-05", war_no: 2, created_by: "ana", created_at: "2026-11-02T02:00:00Z" },
      { id: "c", week_start: "2026-03-30", week_end: "2026-04-05", war_no: 2, created_by: "ana", created_at: "2026-11-02T03:00:00Z" },
      { id: 5 },
    ]);
    assert.deepEqual(groupByWeek(summaries).map((group) => [group.war_no, group.reports.map((report) => report.id)]), [[2, ["c", "b"]], [1, ["a"]]]);
    assert.equal(parseReport({ id: "a", week_start: "2026-03-23", week_end: "2026-03-29", war_no: 1 }), null); // no content
  });

  it("places the saved values on the form: the three concerns and the look-ahead as the fourth row", () => {
    const content = {
      war_no: 2, period_from: "2026-03-30", period_to: "2026-04-05", logbook_days: 3,
      project: {
        project_id: "25PlU02", title: "Dormitory", location: "Butuan City", project_cost: 98064906.95, contractor: "Daniel Olofernes",
        contract_id: "", start_date: "2026-03-28", completion_date: "2027-01-21", status: "ongoing",
      },
      accomplishments: [{ text: "Tile works (10182)" }],
      concerns: { "Issues/ Risk:": [{ text: "Afternoon rain." }], "Personnel/ Equipment Constraints:": [], "Mitigation/ Contingency:": [] },
      look_ahead: [{ text: "Clearing and Grubbing (800): planned Apr 3, 2026 to Apr 14, 2026" }],
    };
    const { project, data } = weeklyFormValues(content, (iso) => `long ${iso}`);
    assert.deepEqual([project.projectId, project.projectCost, project.contractor, project.contractId, project.status], ["25PlU02", 98064906.95, "Daniel Olofernes", "", "ongoing"]);
    assert.deepEqual([data.warNo.value, data.periodFrom.value, data.periodTo.value], ["2", "long 2026-03-30", "long 2026-04-05"]);
    assert.deepEqual(data.accomplishments, [{ value: "Tile works (10182)", confidence: 1 }]);
    assert.deepEqual(Object.keys(data.concerns), ["Issues/ Risk:", "Personnel/ Equipment Constraints:", "Mitigation/ Contingency:", "Look ahead:"]);
    assert.equal(data.concerns["Look ahead:"][0].value, "Clearing and Grubbing (800): planned Apr 3, 2026 to Apr 14, 2026");
    assert.deepEqual(data.concerns["Personnel/ Equipment Constraints:"], []);
  });

  it("has the proxies, the page and the project section", () => {
    for (const path of [
      "src/app/api/projects/[projectId]/weekly-reports/route.ts",
      "src/app/api/projects/[projectId]/weekly-reports/weeks/route.ts",
      "src/app/api/projects/[projectId]/weekly-reports/[reportId]/route.ts",
      "src/app/dashboard/projects/[projectId]/weekly-reports/[reportId]/page.tsx",
      "public/forms/templates/weekly-1-strip-box.png",
      "public/forms/templates/weekly-1-strip-row.png",
    ]) assert.ok(exists(path), path);
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /<ProjectWeeklyReports/);
    assert.match(page, /generateWeeklyReports \? loadWeeklyReportWeeks/); // the weeks: the manager only
  });

  it("lets only the manager delete a saved report, after confirming", () => {
    const route = source("src/app/api/projects/[projectId]/weekly-reports/[reportId]/route.ts");
    assert.match(route, /export async function DELETE\(/);
    assert.match(route, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/weekly-reports\/\$\{reportId\}`, \{ method: "DELETE" \}\)/);
    const section = source("src/components/ProjectWeeklyReports.tsx");
    assert.match(section, /\{canGenerate && \(\s*<>\s*\{" "\}\s*<button type="button" className="pd-small-button" onClick=\{\(\) => void remove\(report\.id\)\} disabled=\{busy\}>Delete<\/button>/);
    assert.match(section, /window\.confirm\("Delete this weekly report\? This cannot be undone\."\)/);
    assert.match(section, /requestJson<unknown>\(weeklyReportsUrl\(projectId, reportId\), \{ method: "DELETE" \}/);
  });
});
