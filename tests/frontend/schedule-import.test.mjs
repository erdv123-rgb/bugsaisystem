import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { buildActivityPayload } from "../../src/lib/project-activities.ts";
import {
  codeFromItemNo,
  filledRowCount,
  importWarnings,
  isImportable,
  letterCode,
  parseScheduleImport,
  rowsFromImport,
  scheduleImportUrl,
} from "../../src/lib/schedule-import.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const imported = (values) => ({
  row_number: 5, item_no: null, work_group: null, unit: null, quantity: null, unit_cost: null, amount: null,
  weight_percent: null, duration_days: null, predecessors: [], notes: [], ...values,
});
// What the backend answers for the PERT-CPM item table of tests/test_schedule_import.py.
const PREVIEW = {
  source: "baseline", filename: "pert-cpm.xlsx", sheet: "PERT-CPM", header_row: 4,
  columns: ["item_no", "description", "unit", "quantity", "unit_cost", "amount", "weight_percent", "duration_days"],
  has_predecessors: false,
  rows: [
    imported({ row_number: 6, item_no: "1.1", work_group: "I GENERAL REQUIREMENTS", description: "Mobilization and demobilization", unit: "lot", quantity: 1, unit_cost: 50000, amount: 50000, weight_percent: 5, duration_days: 7 }),
    imported({ row_number: 7, item_no: "1.2", work_group: "I GENERAL REQUIREMENTS", description: "Temporary facilities", unit: "lot", quantity: 1, unit_cost: 100000, amount: 100000, weight_percent: 10, duration_days: 14 }),
    imported({ row_number: 10, item_no: "2.1", work_group: "II EARTHWORKS", description: "Excavation", unit: "cu.m", quantity: 1200, unit_cost: 350, amount: 420000, weight_percent: 42, duration_days: 20 }),
    imported({ row_number: 11, item_no: "2.2", work_group: "II EARTHWORKS", description: "Backfill and compaction", unit: "cu.m", quantity: 800, unit_cost: 538.5, amount: 430800, weight_percent: 43, duration_days: null }),
  ],
  skipped: [{ row_number: 8, reason: "total or subtotal row", text: "Sub-Total 150000" }, { row_number: 13, reason: "total or subtotal row", text: "TOTAL 1000800" }],
  warnings: [],
};

describe("schedule import: from the file's item table to editor rows", () => {
  it("reads the backend's preview and rejects unexpected answers", () => {
    const parsed = parseScheduleImport(PREVIEW);
    assert.equal(parsed.rows.length, 4);
    assert.equal(parsed.sheet, "PERT-CPM");
    for (const odd of [null, {}, { filename: "x", rows: [{ description: 5 }], header_row: 1 }, "text"]) assert.equal(parseScheduleImport(odd), null);
  });

  it("makes activity codes from item numbers, or A, B, C... when there is none", () => {
    assert.equal(codeFromItemNo("1.1"), "1.1");
    assert.equal(codeFromItemNo("(a)"), "a");
    assert.equal(codeFromItemNo("Item 3"), "Item3");
    assert.equal(codeFromItemNo("—"), "");
    assert.equal(codeFromItemNo(null), "");
    assert.deepEqual([0, 1, 25, 26, 27, 701, 702].map(letterCode), ["A", "B", "Z", "AA", "AB", "ZZ", "AAA"]);
  });

  it("fills the editor with the imported rows and their work groups, keeping wt% aside", () => {
    const { rows, info } = rowsFromImport(parseScheduleImport(PREVIEW), "import-1");
    assert.deepEqual(rows.map((row) => row.code), ["1.1", "1.2", "2.1", "2.2"]);
    assert.deepEqual(rows[0], {
      key: "import-1-0", code: "1.1", item_no: "1.1", work_group: "I GENERAL REQUIREMENTS", description: "Mobilization and demobilization",
      duration_days: "7", predecessors: "", unit: "lot", quantity: "1", unit_cost: "50000", amount: "50000", work_setting: "",
    });
    assert.equal(rows[3].duration_days, ""); // missing in the file
    assert.equal(rows[3].work_group, "II EARTHWORKS");
    assert.deepEqual(Object.values(info.weights), [5, 10, 42, 43]);
    assert.equal(info.filename, "pert-cpm.xlsx");
    assert.equal("rows" in info, false);
  });

  it("generates codes for rows without item numbers, never reusing an item number's code", () => {
    const preview = { ...PREVIEW, rows: [imported({ item_no: "B", description: "x" }), imported({ description: "y" }), imported({ description: "z" })] };
    assert.deepEqual(rowsFromImport(preview, "k").rows.map((row) => row.code), ["B", "A", "C"]);
  });

  it("turns predecessors given as item numbers into activity codes", () => {
    const preview = {
      ...PREVIEW, has_predecessors: true,
      rows: [
        imported({ item_no: "1.1", description: "Clearing", duration_days: 3 }),
        imported({ item_no: "(a)", description: "Layout", duration_days: 2, predecessors: ["1.1"] }),
        imported({ item_no: "2", description: "Excavation", duration_days: 5, predecessors: ["1.1", "(a)", "9.9"] }),
      ],
    };
    const { rows } = rowsFromImport(preview, "k");
    assert.deepEqual(rows.map((row) => row.predecessors), ["", "1.1", "1.1, a, 9.9"]); // 9.9 stays: the review flags it as unknown
  });

  it("leaves dependencies empty when the file has no predecessor column", () => {
    assert.deepEqual(rowsFromImport(PREVIEW, "k").rows.map((row) => row.predecessors), ["", "", "", ""]);
  });
});

describe("schedule import: warnings to check before saving", () => {
  const check = (preview) => {
    const { rows, info } = rowsFromImport(preview, "k");
    return { rows, info, ...importWarnings(rows, info) };
  };

  it("flags missing durations and keeps a clean table quiet", () => {
    const { byKey, summary } = check(PREVIEW);
    assert.deepEqual(byKey, { "k-3": ["No. of days is missing."] });
    assert.deepEqual(summary, ["1 row needs checking (see the Check column)."]);
  });

  it("flags an amount that is not quantity × unit cost, as Save would refuse it", () => {
    const preview = { ...PREVIEW, rows: [imported({ item_no: "1", description: "Excavation", quantity: 800, unit_cost: 538.5, amount: 430750, weight_percent: 100, duration_days: 5 })] };
    const { rows, byKey } = check(preview);
    assert.match(byKey["k-0"][0], /Amount 430,750\.00 is not quantity × unit cost \(430,800\.00\)\. Correct one of them, or clear the unit cost/);
    assert.match(buildActivityPayload(rows).message, /does not match quantity × unit cost/);
    // Clearing the unit cost keeps the file's amount as a lump sum.
    const lumpSum = [{ ...rows[0], unit_cost: "" }];
    assert.equal(buildActivityPayload(lumpSum).ok, true);
  });

  it("flags wt% that does not add up to about 100% and rows without wt%", () => {
    const preview = { ...PREVIEW, rows: PREVIEW.rows.map((row, index) => ({ ...row, weight_percent: index === 0 ? null : row.weight_percent, duration_days: 5 })) };
    assert.deepEqual(check(preview).summary, ["The wt% of the imported rows adds up to 95%, not 100%.", "1 imported row has no wt%."]);
    const close = { ...PREVIEW, rows: PREVIEW.rows.map((row, index) => ({ ...row, weight_percent: index === 0 ? 5.4 : row.weight_percent, duration_days: 5 })) };
    assert.deepEqual(check(close).summary, []); // 100.4% is within rounding
  });

  it("flags duplicate codes and the file's unreadable numbers", () => {
    const preview = { ...PREVIEW, rows: [
      imported({ item_no: "1", description: "x", duration_days: 2, notes: ['The quantity "TBD" is not a number.'] }),
      imported({ item_no: "1", description: "y", duration_days: 2.5 }),
    ] };
    const { byKey } = check(preview);
    assert.deepEqual(byKey["k-0"], ['The quantity "TBD" is not a number.', "Code 1 is used by more than one row."]);
    assert.deepEqual(byKey["k-1"], ["No. of days must be whole days.", "Code 1 is used by more than one row."]);
  });

  it("recomputes as the manager edits the rows", () => {
    const { rows, info } = rowsFromImport(PREVIEW, "k");
    const edited = rows.map((row) => (row.key === "k-3" ? { ...row, duration_days: "12" } : row));
    assert.deepEqual(importWarnings(edited, info), { byKey: {}, summary: [] });
    assert.equal(buildActivityPayload(edited).ok, true);
  });
});

describe("schedule import: wiring (a preview; nothing saved before Save)", () => {
  const editor = source("src/components/ActivityEditor.tsx");

  it("posts to this app's import route, which forwards to the manager-only backend endpoint", () => {
    assert.equal(scheduleImportUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/activities/import`);
    const route = source("src/app/api/projects/[projectId]/activities/import/route.ts");
    assert.match(route, /if \(!isUuid\(projectId\)\)/);
    assert.match(route, /proxyToBackend\(\s*`\/api\/v1\/projects\/\$\{projectId\}\/activities\/import`,\s*\{ method: "POST", body: await request\.formData\(\) \}/);
    assert.match(editor, /requestJson<unknown>\(scheduleImportUrl\(projectId\), \{ method: "POST", body \}/);
  });

  it("only fills the editor: saving stays the one PUT behind Save activities", () => {
    const importFn = editor.slice(editor.indexOf("async function importTable"), editor.indexOf("function discardImport"));
    assert.doesNotMatch(importFn, /activitiesUrl|method: "PUT"|router\.(push|refresh)/);
    assert.match(importFn, /setRows\(result\.rows\);\s*setImported\(result\.info\);/);
    assert.equal((editor.match(/method: "PUT"/g) ?? []).length, 1);
    assert.match(editor, /Nothing is saved until you click Save activities/);
    assert.match(editor, /window\.confirm\(`Replace the \$\{filled\}/);
  });

  it("says PDF baselines cannot be imported and keeps manual entry", () => {
    assert.equal(isImportable("pert-cpm.xlsx"), true);
    assert.equal(isImportable("SCHEDULE.CSV"), true);
    assert.equal(isImportable("pert-cpm.pdf"), false);
    assert.match(editor, /is not an Excel or CSV file, so it cannot be imported\. Choose the schedule&apos;s \.xlsx or \.csv file instead, or enter the activities by hand\./);
    assert.match(source("src/app/dashboard/projects/[projectId]/schedule/page.tsx"), /baselineFilename=\{project\.pert_cpm\.filename\}/);
  });

  it("asks before replacing rows already in the editor", () => {
    assert.equal(filledRowCount([{ key: "a", code: "", description: "", predecessors: "" }]), 0);
    assert.equal(filledRowCount([{ key: "a", code: "A", description: "", predecessors: "" }]), 1);
  });
});
