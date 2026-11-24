import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { CONTINUED, fitCells } from "../../src/lib/forms/weekly.ts";
import {
  canEditContractChanges,
  canGenerateMonthlyReports,
  canViewMonthlyReports,
  contractChangePayload,
  contractInputs,
  groupByMonth,
  monthLabel,
  monthlyContractUrl,
  monthlyProject,
  monthlyReportPagePath,
  monthlyReportsUrl,
  parseMonthlyReport,
  parseMonthlySummaries,
  parseMonths,
  statementTexts,
  swaFromContent,
} from "../../src/lib/monthly-reports.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const exists = (path) => existsSync(new URL(`../../${path}`, import.meta.url));
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const REPORT_ID = "22222222-2222-4222-8222-222222222222";

const STATEMENT = {
  original_contract_amount: 98064906.95, revised_contract_amount: 98064906.95, change_order: false, effectivity_date: "2026-03-28",
  suspension_days: 0, extension_days: 0, original_contract_days: 300, revised_contract_days: 300, original_expiry_date: "2027-01-21",
  revised_expiry_date: "2027-01-21", contract_time_elapsed: 34, calendar_days_elapsed: 34, percent_time_elapsed: 11.33,
  planned_percent: 6.5, actual_percent: 1.25, slippage: -5.25, status: "behind", remarks: "Behind schedule",
};
const item = (itemNo, amount, previous, now) => ({
  kind: "item", item_no: itemNo, description: `Item ${itemNo}`, unit: "l.s", quantity: 1, unit_cost: amount, amount, weight: 50,
  qty: { previous, this_period: now - previous, to_date: now },
  percent: { previous: previous * 50, this_period: (now - previous) * 50, to_date: now * 50, balance: 50 - now * 50 },
  cost: { previous: previous * amount, this_period: (now - previous) * amount, to_date: now * amount, balance: amount - now * amount },
});
const CONTENT = {
  mpr_no: 2, month: "2026-04", period_start: "2026-04-01", as_of: "2026-04-30", logbook_days: 1,
  project: {
    project_id: "25PlU02", title: "Dormitory", location: "Butuan City", project_cost: 98064906.95, contractor: "Daniel olofernes",
    contract_id: "", start_date: "2026-03-28", completion_date: "2027-01-21", status: "ongoing",
  },
  statement: STATEMENT,
  concerns: { "Issues/ Risk:": [], "Personnel/ Equipment Constraints:": [], "Mitigation/ Contingency:": [] },
  swa: {
    rows: [{ kind: "group", label: "PART II. CIVIL" }, item("800", 100, 0.25, 0.5), item("801", 300, 0, 0)],
    totals: { total_contract_cost: 400, weight: 100, percent: { previous: 5, this_period: 10, to_date: 15, balance: 85 }, cost: { previous: 10, this_period: 20, to_date: 30, balance: 370 } },
  },
};

describe("monthly reports (roles, URLs, answers)", () => {
  it("lets only the manager generate and enter contract changes; the manager, site engineer and contractor view", () => {
    for (const check of [canGenerateMonthlyReports, canEditContractChanges]) {
      assert.equal(check("manager"), true);
      for (const role of ["site_engineer", "contractor", "admin", "pending"]) assert.equal(check(role), false);
    }
    for (const role of ["manager", "site_engineer", "contractor"]) assert.equal(canViewMonthlyReports(role), true);
    for (const role of ["admin", "pending"]) assert.equal(canViewMonthlyReports(role), false);
    assert.equal(monthlyReportsUrl(PROJECT_ID, "months"), `/api/projects/${PROJECT_ID}/monthly-reports/months`);
    assert.equal(monthlyReportPagePath(PROJECT_ID, REPORT_ID), `/dashboard/projects/${PROJECT_ID}/monthly-reports/${REPORT_ID}`);
    assert.equal(monthlyContractUrl(PROJECT_ID, REPORT_ID), `/api/projects/${PROJECT_ID}/monthly-reports/${REPORT_ID}/contract`);
    assert.equal(monthLabel("2026-03-01"), "March 2026");
  });

  it("reads the months, the history (grouped by month) and a report", () => {
    assert.deepEqual(parseMonths([{ month_start: "2026-04-01", as_of: "2026-04-30", mpr_no: 2, logbook_days: 1 }, { mpr_no: "x" }]), [
      { month_start: "2026-04-01", as_of: "2026-04-30", mpr_no: 2, logbook_days: 1 },
    ]);
    const summaries = parseMonthlySummaries([
      { id: "a", month_start: "2026-03-01", as_of: "2026-03-31", mpr_no: 1, created_by: "ana", created_at: "2026-11-03T01:00:00Z" },
      { id: "b", month_start: "2026-04-01", as_of: "2026-04-30", mpr_no: 2, created_by: "ana", created_at: "2026-11-03T02:00:00Z" },
      { id: "c", month_start: "2026-04-01", as_of: "2026-04-30", mpr_no: 2, created_by: "ana", created_at: "2026-11-03T03:00:00Z" },
    ]);
    assert.deepEqual(groupByMonth(summaries).map((group) => [group.mpr_no, group.reports.map((report) => report.id)]), [[2, ["c", "b"]], [1, ["a"]]]);
    assert.ok(parseMonthlyReport({ id: "a", month_start: "2026-04-01", as_of: "2026-04-30", mpr_no: 2, content: CONTENT }));
    assert.equal(parseMonthlyReport({ id: "a", month_start: "2026-04-01", as_of: "2026-04-30", mpr_no: 2, content: { project: {} } }), null);
  });

  it("starts the editable cells from the report's saved values (blank amount when there is no change order)", () => {
    assert.deepEqual(contractInputs(STATEMENT), { amount: "", suspension: "0", extension: "0" });
    assert.deepEqual(
      contractInputs({ ...STATEMENT, revised_contract_amount: 99000000.5, change_order: true, suspension_days: 5, extension_days: 10 }),
      { amount: "99000000.5", suspension: "5", extension: "10" },
    );
  });

  it("checks the contract values: blank amount = no change order, whole days only", () => {
    assert.deepEqual(contractChangePayload("", "", "0"), { ok: true, payload: { revised_contract_amount: null, suspension_days: 0, extension_days: 0 } });
    assert.deepEqual(contractChangePayload("99,000,000.50", "5", "10"), { ok: true, payload: { revised_contract_amount: 99000000.5, suspension_days: 5, extension_days: 10 } });
    assert.equal(contractChangePayload("abc", "0", "0").ok, false);
    assert.equal(contractChangePayload("-1", "0", "0").ok, false);
    assert.equal(contractChangePayload("", "1.5", "0").ok, false);
    assert.equal(contractChangePayload("", "0", "-2").ok, false);
  });
});

describe("monthly report values on the form", () => {
  it("writes the statement in the printed order, with None for no suspension or extension", () => {
    const { rows, remarks } = statementTexts(STATEMENT, (iso) => `long ${iso}`);
    assert.deepEqual(rows, [
      "98,064,906.95", "98,064,906.95", "long 2026-03-28", "None", "None", "300 C.D.", "long 2027-01-21", "long 2027-01-21",
      "34 C.D.", "34 C.D.", "11.33%", "1.25%", "-5.25%", // Planning Accomplishment: the SWA's % To Date
    ]);
    assert.equal(remarks, "Behind schedule");
    const changed = statementTexts({ ...STATEMENT, suspension_days: 5, extension_days: 10, slippage: 2, revised_contract_days: 315 }, (iso) => iso);
    assert.deepEqual([changed.rows[3], changed.rows[4], changed.rows[5], changed.rows[12]], ["5 C.D.", "10 C.D.", "315 C.D.", "+2.00%"]);
    assert.equal(statementTexts({ ...STATEMENT, slippage: null }, (iso) => iso).rows[12], "—");
    assert.equal(statementTexts({ ...STATEMENT, actual_percent: null, slippage: null }, (iso) => iso).rows[11], "0.00%");
  });

  it("draws the saved SWA columns and totals as computed by the backend", () => {
    const { rows, items, totals } = swaFromContent(CONTENT);
    assert.deepEqual(rows[0], { kind: "group", label: "PART II. CIVIL" });
    assert.equal(items[0], null);
    assert.deepEqual(rows[1], { kind: "item", itemNo: "800", description: "Item 800", unit: "l.s", quantity: 1, unitCost: 100, totalContractCost: 100, previousQty: 0.25, thisPeriodQty: 0.25 });
    assert.deepEqual(items[1].percent, { previous: 12.5, thisPeriod: 12.5, toDate: 25, balance: 25 });
    assert.deepEqual(items[1].cost, { previous: 25, thisPeriod: 25, toDate: 50, balance: 50 });
    assert.deepEqual(totals.percent, { previous: 5, thisPeriod: 10, toDate: 15, balance: 85 });
    assert.equal(monthlyProject(CONTENT).projectId, "25PlU02");
  });

  it("fits concerns in their fixed rows, smaller if needed, and sends the rest to a continuation sheet", () => {
    const short = fitCells([["Afternoon rain."], [], [], []], [25, 28, 25, 26], 354);
    assert.equal(short.mode.name, "normal");
    assert.deepEqual(short.continued, []);
    const many = Array.from({ length: 6 }, (_, n) => `Delayed delivery of concrete hollow blocks number ${n + 1} (on 2 days)`);
    const fitted = fitCells([many, [], [], []], [25, 28, 25, 26], 354);
    assert.equal(fitted.mode.name, "compact");
    assert.equal(fitted.lines[0].at(-1).text, CONTINUED);
    assert.deepEqual(fitted.continued, [{ section: 0, items: [1, 2, 3, 4, 5] }]);
  });

  it("has the proxies, the page, the project sections, and no calculation left in the browser", () => {
    for (const path of [
      "src/app/api/projects/[projectId]/monthly-reports/route.ts",
      "src/app/api/projects/[projectId]/monthly-reports/months/route.ts",
      "src/app/api/projects/[projectId]/monthly-reports/[reportId]/route.ts",
      "src/app/api/projects/[projectId]/monthly-reports/[reportId]/contract/route.ts",
      "src/app/dashboard/projects/[projectId]/monthly-reports/[reportId]/page.tsx",
    ]) assert.ok(exists(path), path);
    for (const path of ["src/lib/forms/monthly.ts", "src/components/ProjectContractChanges.tsx", "src/app/api/projects/[projectId]/contract-changes/route.ts"]) {
      assert.equal(exists(path), false, path);
    }
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /<ProjectMonthlyReports/);
    assert.doesNotMatch(page, /ProjectContractChanges|loadContractChanges/); // no separate card: edited on the report
    assert.doesNotMatch(source("src/components/forms/MonthlyDocument.tsx"), /computeTimeElapsed|computeSwa/);
  });

  it("lets only the manager delete a saved report, after confirming", () => {
    const route = source("src/app/api/projects/[projectId]/monthly-reports/[reportId]/route.ts");
    assert.match(route, /export async function DELETE\(/);
    assert.match(route, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/monthly-reports\/\$\{reportId\}`, \{ method: "DELETE" \}\)/);
    const section = source("src/components/ProjectMonthlyReports.tsx");
    assert.match(section, /\{canGenerate && \(\s*<>\s*\{" "\}\s*<button type="button" className="pd-small-button" onClick=\{\(\) => void remove\(report\.id\)\} disabled=\{busy\}>Delete<\/button>/);
    assert.match(section, /window\.confirm\("Delete this monthly report\? This cannot be undone\."\)/);
    assert.match(section, /requestJson<unknown>\(monthlyReportsUrl\(projectId, reportId\), \{ method: "DELETE" \}/);
  });

  it("lets the manager edit the three contract cells on the report; others only view; inputs never print", () => {
    const reportPage = source("src/app/dashboard/projects/[projectId]/monthly-reports/[reportId]/page.tsx");
    assert.match(reportPage, /edit=\{canEditContractChanges\(user\.role\) \? \{ projectId, reportId \} : undefined\}/);
    const document = source("src/components/forms/MonthlyDocument.tsx");
    for (const label of ["Revised Contract Amount", "Shutdown Time due to Suspension (days)", "Approved Contract Time Extensions (days)"]) {
      assert.ok(document.includes(`label: "${label}"`), label);
    }
    assert.match(document, /\{ row: 1, key: "amount"/);
    assert.match(document, /\{ row: 3, key: "suspension"/);
    assert.match(document, /\{ row: 4, key: "extension"/);
    assert.match(document, /className="tpl-edit no-print"/); // the inputs: on screen only
    assert.match(document, /<div className="tpl-print-only"><Value box=\{box\} field=\{text\} \/><\/div>/); // the saved value prints
    assert.match(document, /method: "PUT"/);
    assert.match(document, /setReport\(updated\.content\)/); // the statement as computed again by the backend
    const css = source("src/styles/forms/forms.css");
    assert.match(css, /\.tpl-print-only \{ display: none; \}/);
    assert.match(css, /@media print \{[^}]*\.no-print \{ display: none !important; \}[\s\S]*\.tpl-print-only \{ display: block; \}/);
  });
});
