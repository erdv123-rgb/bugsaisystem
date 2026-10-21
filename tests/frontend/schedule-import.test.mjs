import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  BASIS_LABELS,
  flaggedCount,
  importBody,
  isImportable,
  parseScheduleImport,
  replaceQuestion,
  saveBody,
  scheduleImportUrl,
  scheduleSaveUrl,
} from "../../src/lib/schedule-import.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const HASH = "a".repeat(64);
const activity = (values) => ({
  row_number: 6, code: "1.1", item_no: "1.1", work_group: "I GENERAL REQUIREMENTS", description: "Mobilization", unit: "lot",
  quantity: 1, unit_cost: 50000, amount: 50000, weight_percent: 5, duration_days: 7, predecessors: [], work_setting: null,
  planned_start: "2025-03-28", planned_finish: "2025-04-30", total_float: null, is_critical: false, warnings: [], ...values,
});
// What the backend answers for the bar-chart PERT-CPM of tests/test_schedule_build.py.
const PREVIEW = {
  source: "baseline", filename: "pert-cpm.xlsx", import_hash: HASH, sheet: "PERT-CPM", header_row: 4, columns: [],
  basis: "bar_chart",
  activities: [
    activity({}),
    activity({ row_number: 7, code: "1.1-1", item_no: "1.1", description: "Temporary facilities", warnings: ["Amount 100,000.00 is not quantity × unit cost (90,000.00); the file's amount is kept."] }),
  ],
  renamed_codes: ["1.1 (row 7) became 1.1-1"],
  ambiguous_predecessors: [],
  critical_path: null,
  planned_start: "2025-03-28", planned_finish: "2025-04-30", project_end_date: "2026-12-20", days_beyond_end: 0,
  skipped: [{ row_number: 8, reason: "total or subtotal row", text: "TOTAL" }],
  warnings: ["The wt% column adds up to 10%, not 100%."],
};

describe("schedule import: the read-only preview", () => {
  it("reads the backend's preview and rejects unexpected answers", () => {
    const parsed = parseScheduleImport(PREVIEW);
    assert.equal(parsed.activities.length, 2);
    assert.equal(parsed.basis, "bar_chart");
    assert.equal(parsed.critical_path, null);
    assert.deepEqual(parsed.renamed_codes, ["1.1 (row 7) became 1.1-1"]);
    for (const odd of [
      null, {}, "text",
      { ...PREVIEW, basis: "typed" },
      { ...PREVIEW, import_hash: undefined },
      { ...PREVIEW, activities: [{ code: "1.1" }] },
    ]) assert.equal(parseScheduleImport(odd), null);
  });

  it("explains where the dates came from", () => {
    assert.match(BASIS_LABELS.dependencies, /CPM from the file's Predecessor column and No\. of Days/);
    assert.match(BASIS_LABELS.dates, /Start and Finish columns\. The file has no dependencies, so float and the critical path are not available/);
    assert.match(BASIS_LABELS.bar_chart, /bar chart/);
  });

  it("counts the rows to check", () => {
    assert.equal(flaggedCount(parseScheduleImport(PREVIEW)), 1);
  });

  it("asks before replacing a saved schedule, not before the first save", () => {
    assert.equal(replaceQuestion(0, 4), null);
    assert.match(replaceQuestion(12, 4), /^Replace the 12 saved activities with the 4 imported activities\? The whole schedule is replaced/);
  });
});

describe("schedule import: requests", () => {
  const file = new File(["Item No.,Work Description\n"], "plan.csv", { type: "text/csv" });

  it("previews the baseline, or a chosen .xlsx/.csv file", () => {
    assert.equal(scheduleImportUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/activities/import`);
    assert.equal([...importBody(null).keys()].length, 0);
    assert.equal(importBody(file).get("file").name, "plan.csv");
    assert.equal(isImportable("pert-cpm.xlsx"), true);
    assert.equal(isImportable("SCHEDULE.CSV"), true);
    assert.equal(isImportable("pert-cpm.pdf"), false);
  });

  it("saves with the preview's hash, and the chosen file again (never typed rows)", () => {
    assert.equal(scheduleSaveUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/activities`);
    const baseline = saveBody({ import_hash: HASH, source: "baseline" }, file);
    assert.deepEqual([...baseline.keys()], ["import_hash"]);
    const upload = saveBody({ import_hash: HASH, source: "upload" }, file);
    assert.deepEqual([...upload.keys()], ["import_hash", "file"]);
    assert.equal(upload.get("import_hash"), HASH);
  });
});

describe("schedule import: wiring", () => {
  const setup = source("src/components/ScheduleImport.tsx");

  it("previews through this app's route and saves only with Save schedule", () => {
    const route = source("src/app/api/projects/[projectId]/activities/import/route.ts");
    assert.match(route, /proxyToBackend\(\s*`\/api\/v1\/projects\/\$\{projectId\}\/activities\/import`,\s*\{ method: "POST", body: await request\.formData\(\) \}/);
    assert.match(setup, /requestJson<unknown>\(scheduleImportUrl\(projectId\), \{ method: "POST", body: importBody\(chosen\) \}/);
    assert.match(setup, /requestJson<unknown>\(scheduleSaveUrl\(projectId\), \{ method: "PUT", body: saveBody\(preview, file\) \}/);
    assert.equal((setup.match(/method: "PUT"/g) ?? []).length, 1);
    const importFn = setup.slice(setup.indexOf("async function importFile"), setup.indexOf("async function save"));
    assert.doesNotMatch(importFn, /method: "PUT"|router\.(push|refresh)/);
    assert.match(setup, /onClick=\{save\}[^>]*>\{busy === "save" \? "Saving…" : "Save schedule"\}/);
  });

  it("confirms before replacing the saved schedule", () => {
    assert.match(setup, /const question = replaceQuestion\(savedCount, preview\.activities\.length\);\s*if \(question && !window\.confirm\(question\)\) return;/);
    assert.match(source("src/app/dashboard/projects/[projectId]/schedule/page.tsx"), /savedCount=\{saved\.activities\.length\}/);
  });

  it("shows the renamed codes, ambiguous predecessors, skipped rows and warnings, read-only", () => {
    for (const part of [
      "Repeated codes were made unique:", "Predecessors naming a repeated item were linked to its first occurrence:",
      "Skipped: ", "To change them, correct the file and import it again.", "<td>{floatLabel(activity)}</td>",
      'preview.critical_path === null ? "not available"',
    ]) assert.ok(setup.includes(part), part);
  });

  it("explains that a PDF or image baseline must be imported from its Excel/CSV version", () => {
    assert.match(setup, /is a PDF or an image, so the schedule cannot be read from it\. Import the schedule from the Excel \(\.xlsx\) or CSV version of the same PERT-CPM\./);
    assert.match(setup, /A CSV file has no colours, so it needs a Predecessor column or Start and Finish columns\./);
  });
});
