import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { actualSourceText, hasSwaActual, parseProjectProgress } from "../../src/lib/progress.ts";
import { canUploadSwa, checksSummary, parseSwaPreview, parseSwaUploads, percent, slippageText, swaUrl } from "../../src/lib/swa-uploads.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

describe("the SWA the manager uploads (Excel)", () => {
  it("is offered to the manager only, on the project page", () => {
    assert.equal(canUploadSwa("manager"), true);
    for (const role of ["site_engineer", "contractor", "admin", "pending"]) assert.equal(canUploadSwa(role), false);
    // Only the manager's sidebar has "Monthly SWA"; a typed ?section=swa shows Overview to the others.
    assert.match(source("src/lib/project-sections.ts"), /swa: canUploadSwa\(role\)/);
    assert.match(source("src/app/dashboard/projects/[projectId]/page.tsx"), /<ProjectSwaUploads projectId=\{project\.id\} startDate=\{swaRange\?\.start \?\? project\.start_date\} endDate=\{swaRange\?\.end \?\? project\.end_date\} today=\{today\} \/>/);
    assert.equal(swaUrl("p 1"), "/api/projects/p%201/swa");
    assert.equal(swaUrl("p", "preview"), "/api/projects/p/swa/preview");
  });

  it("reads the preview and the uploads, and refuses anything else", () => {
    assert.equal(parseSwaPreview({ as_of: "2026-08-31" }), null);
    const preview = parseSwaPreview({
      filename: "swa.xlsx", file_hash: "ab", as_of: "2026-08-31", sheet: "SWA", planned_percent: 98.522, can_save: true,
      computed: { actual_percent: 59.22, actual_from: "printed_total", this_period_percent: 10.97, previous_percent: 48.25, total_contract_amount: 1, items: 110 },
      checks: [{ level: "warning", code: "not_in_bill", message: "Not in the PERT-CPM bill: 804(5).", count: 1 }, { level: "bad" }], items: [],
    });
    assert.equal(preview.checks.length, 1);
    assert.equal(slippageText(preview.computed.actual_percent, preview.planned_percent), "-39.30%");
    assert.equal(slippageText(5, null), "—");
    assert.equal(percent(59.22), "59.22%");
    assert.equal(checksSummary(preview.checks), "1 warning");
    assert.equal(checksSummary([{ level: "error" }, { level: "warning" }, { level: "warning" }]), "1 problem, 2 warnings");
    assert.equal(checksSummary([]), "No problems found");
    assert.deepEqual(parseSwaUploads([{ id: "1", as_of: "2026-08-31", actual_percent: 59.22, checks: null }, { id: 2 }]).map((item) => item.id), ["1"]);
    // An SWA without its printed total: read (to show why it cannot be saved), never computed here.
    const noTotal = parseSwaPreview({
      filename: "swa.xlsx", file_hash: "cd", as_of: "2026-08-31", can_save: false, computed: { actual_percent: null, actual_from: "printed_total", items: 2 },
      checks: [{ level: "error", code: "no_total", message: "The SWA has no total accomplishment to date (%).", count: 1 }],
      items: [{ item_no: "A1", description: "Excavation", unit: "cu.m.", quantity: 50, to_date: null, percent_done: null, weight: null }],
    });
    assert.equal(noTotal.computed.actual_percent, null);
    assert.equal(noTotal.can_save, false);
    assert.equal(percent(noTotal.items[0].percent_done), "—"); // a blank cell stays blank
    const component = source("src/components/ProjectSwaUploads.tsx");
    assert.match(component, /item\.to_date === null \? "" : item\.to_date\.toLocaleString\("en-US"\)/);
    assert.match(component, /encode it on the SWA, then upload it again/);
  });

  it("says in Progress where the actual comes from", () => {
    const progress = parseProjectProgress({
      available: true, as_of: "2026-09-08", weighting: "amount", planned_percent: 98.5, actual_percent: 60, slippage: -38.5, status: "critical",
      thresholds: {}, verified_logbooks: 12, last_verified_date: "2026-09-05", activities: [], curve: [], orphaned: [], unmatched_logbooks: [],
      swa: { as_of: "2026-08-31", actual_percent: 59.22, filename: "swa.xlsx" },
    });
    assert.deepEqual(progress.swa, { as_of: "2026-08-31", actual_percent: 59.22, filename: "swa.xlsx" });
    assert.equal(hasSwaActual(progress), true); // the SWA alone gives the actual
    assert.equal(hasSwaActual({ ...progress, swa: null }), false);
    assert.match(actualSourceText(progress, (iso) => iso), /^Actual progress: the SWA as of 2026-08-31 \(59\.22%\), as encoded by the Manager and held until the next SWA\./);
    assert.match(actualSourceText(progress, (iso) => iso), /daily logbooks \(12 verified, latest 2026-09-05\) are site records and do not change it/);
    assert.match(actualSourceText({ ...progress, swa: null }, (iso) => iso), /^No SWA uploaded yet: the actual progress comes only from the SWA the Manager uploads\./);
  });
});

describe("one SWA workbook updated every month", () => {
  it("reads the workbook's month sheets and the SWA a save replaces", async () => {
    const { parseSwaPreview } = await import("../../src/lib/swa-uploads.ts");
    const base = { file_hash: "h", as_of: "2026-02-28", computed: { actual_percent: 30 }, sheet: "Feb" };
    const preview = parseSwaPreview({
      ...base, sheets: [{ name: "Jan", as_of: "2026-01-31" }, { name: "Feb", as_of: null }, { bad: 1 }],
      replaces: [{ id: "u1", as_of: "2026-02-28", actual_percent: 28, filename: "SWA.xlsx" }],
    });
    assert.deepEqual(preview.sheets, [{ name: "Jan", as_of: "2026-01-31" }, { name: "Feb", as_of: null }]);
    assert.deepEqual(preview.replaces.map((item) => item.id), ["u1"]);
    const old = parseSwaPreview(base); // an older backend: no sheets, nothing replaced
    assert.deepEqual([old.sheets, old.replaces], [[], []]);
  });
});

describe("a saved SWA opens when clicked", () => {
  it("reads the opened SWA's details", async () => {
    const { parseSwaDetail } = await import("../../src/lib/swa-uploads.ts");
    const detail = parseSwaDetail({
      id: "u1", as_of: "2026-03-31", actual_percent: 35.46, filename: "SWA.xlsx", checks: [{ level: "warning", code: "x", message: "m", count: 1 }],
      sheet: "Mar", computed: { actual_percent: 35.46 }, planned_percent: 0.24, items: [{ item_no: "A1" }],
    });
    assert.deepEqual([detail.sheet, detail.planned_percent, detail.items.length, detail.checks.length], ["Mar", 0.24, 1, 1]);
    assert.equal(parseSwaDetail({ id: "u1", as_of: "2026-03-31", actual_percent: 1 }), null); // no figures
  });

  it("opens its checks from the row or the warnings, and its Excel from the file name", () => {
    const component = readFileSync(new URL("../../src/components/ProjectSwaUploads.tsx", import.meta.url), "utf8");
    assert.match(component, /<Link className="swa-open-link" href=\{swaViewPath\(projectId, upload\.id\)\}[^>]*>\{upload\.filename\}<\/Link>/);
    assert.match(component, /className="swa-open-link" onClick=\{\(\) => void toggle\(upload\)\}>\{checksSummary\(upload\.checks\)\}/);
    assert.match(component, /<SwaFigures data=\{detail\} \/>/);
  });
});

describe("the SWA proxy routes", () => {
  it("pass opening a saved SWA (GET) and deleting it to the backend", () => {
    const route = readFileSync(new URL("../../src/app/api/projects/[projectId]/swa/[uploadId]/route.ts", import.meta.url), "utf8");
    assert.match(route, /export async function GET\(/);
    assert.match(route, /export async function DELETE\(/);
  });
});

describe("the uploaded SWA's Excel file", () => {
  it("is downloaded through its own route when it was kept", async () => {
    const { swaFileUrl } = await import("../../src/lib/swa-uploads.ts");
    assert.equal(swaFileUrl("p 1", "u1"), "/api/projects/p%201/swa/u1/file");
    const route = readFileSync(new URL("../../src/app/api/projects/[projectId]/swa/[uploadId]/file/route.ts", import.meta.url), "utf8");
    assert.match(route, /proxyFileFromBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/swa\/\$\{uploadId\}\/file`\)/);
    const component = readFileSync(new URL("../../src/components/ProjectSwaUploads.tsx", import.meta.url), "utf8");
    assert.match(component, /\{upload\.has_file && <a className="pd-small-button" href=\{swaFileUrl\(projectId, upload\.id\)\} download/);
  });
});

describe("the SWA's Excel page", () => {
  it("shows the stored Excel as Excel shows it, opening on the month's sheet that was read", async () => {
    const { swaViewPath } = await import("../../src/lib/swa-uploads.ts");
    assert.equal(swaViewPath("p1", "u1"), "/dashboard/projects/p1/swa/u1");
    const page = readFileSync(new URL("../../src/app/dashboard/projects/[projectId]/swa/[uploadId]/page.tsx", import.meta.url), "utf8");
    assert.match(page, /<ExcelFileView data=\{data\} initialSheet=\{upload\.sheet \|\| undefined\} \/>/);
    assert.match(page, /if \(!canUploadSwa\(user\.role\)\) redirect/);
    const workbook = readFileSync(new URL("../../src/components/forms/ExcelWorkbook.tsx", import.meta.url), "utf8");
    assert.match(workbook, /sheets\.findIndex\(\(tab\) => tab\.name === initialSheet\)/);
  });
});

describe("the monthly SWA's reporting periods", () => {
  it("start on the project's start date, then each calendar month, newest first", async () => {
    const { reportingPeriods } = await import("../../src/lib/swa-uploads.ts");
    assert.deepEqual(reportingPeriods("2026-02-25", "2026-05-10").reverse(), [
      { as_of: "2026-02-28", label: "February 25-28, 2026" },
      { as_of: "2026-03-31", label: "March 1-31, 2026" },
      { as_of: "2026-04-30", label: "April 1-30, 2026" },
      { as_of: "2026-05-10", label: "May 1-10, 2026 (to date)" },
    ]);
  });

  it("stop at the project's end, cross the year and know leap years", async () => {
    const { reportingPeriods } = await import("../../src/lib/swa-uploads.ts");
    assert.deepEqual(reportingPeriods("2027-12-15", "2028-06-01", "2028-02-10").map((p) => p.label), [
      "February 1-10, 2028", "January 1-31, 2028", "December 15-31, 2027",
    ]);
    assert.equal(reportingPeriods("2028-02-01", "2028-03-05")[1].label, "February 1-29, 2028");
    assert.deepEqual(reportingPeriods("2026-12-01", "2026-11-26"), []); // not started yet
    assert.deepEqual(reportingPeriods("bad", "2026-11-26"), []);
  });

  it("are offered in the upload form, with the months already uploaded marked", () => {
    const component = readFileSync(new URL("../../src/components/ProjectSwaUploads.tsx", import.meta.url), "utf8");
    assert.match(component, /const periods = reportingPeriods\(startDate, today, endDate\);/);
    assert.match(component, /\{period\.label\}\{saved \? " ✓ uploaded" : ""\}/);
  });
});

describe("the Excel window with many sheets", () => {
  it("keeps the tabs on one scrolling row so the zoom bar stays in view", () => {
    const css = readFileSync(new URL("../../src/styles/xlsx.css", import.meta.url), "utf8");
    assert.match(css, /\.xlsx-tabs \{[^}]*overflow-x: auto/);
    assert.match(css, /\.xlsx-zoombar \{[^}]*flex: none/);
    const workbook = readFileSync(new URL("../../src/components/forms/ExcelWorkbook.tsx", import.meta.url), "utf8");
    assert.match(workbook, /ref=\{tabs\}/);
  });
});

describe("one reporting-period choice, from the PERT-CPM's dates", () => {
  it("takes the schedule's first start and last finish", async () => {
    const { scheduleRange } = await import("../../src/lib/swa-uploads.ts");
    assert.deepEqual(scheduleRange([
      { planned_start: "2026-04-01", planned_finish: "2026-04-02" }, { planned_start: "2026-03-28", planned_finish: "2027-01-21" },
      { planned_start: "2026-04-03", planned_finish: "2026-07-25" },
    ]), { start: "2026-03-28", end: "2027-01-21" });
    assert.equal(scheduleRange([]), null);
  });

  it("is the form's dropdown only, which reads that month's sheet again after a preview", () => {
    const component = readFileSync(new URL("../../src/components/ProjectSwaUploads.tsx", import.meta.url), "utf8");
    assert.equal((component.match(/<select /g) ?? []).length, 1);
    assert.match(component, /if \(file\) void runPreview\(\{ sheet: "", as_of: value \}\);/);
    const page = readFileSync(new URL("../../src/app/dashboard/projects/[projectId]/page.tsx", import.meta.url), "utf8");
    assert.match(page, /const swaRange = "error" in sheet \? null : scheduleRange\(sheet\.rows\);/);
    assert.match(page, /startDate=\{swaRange\?\.start \?\? project\.start_date\} endDate=\{swaRange\?\.end \?\? project\.end_date\}/);
  });
});
