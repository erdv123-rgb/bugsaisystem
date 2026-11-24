import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { blankRow, datesFromCpm, editActivitiesUrl, editPayload, parseNumber, rowsFromActivities, rowsTotal } from "../../src/lib/activity-editor.ts";
import { canEditActivities } from "../../src/lib/project-activities.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const SAVED = [
  { code: "A", item_no: "803", work_group: "PART II", description: "Structure Excavation", duration_days: 16, predecessors: [], unit: "cu.m", quantity: 782.09, unit_cost: 326.05, amount: 255002.08, work_setting: "outdoor", planned_start: "2025-03-28", planned_finish: "2025-04-12", total_float: 0, is_critical: true },
  { code: "B", item_no: "804", work_group: "PART II", description: "Embankment", duration_days: 20, predecessors: ["A"], unit: "cu.m", quantity: null, unit_cost: null, amount: 1130612.94, work_setting: null, planned_start: "2025-04-13", planned_finish: "2025-05-02", total_float: 0, is_critical: true },
];

describe("editing the PERT-CPM schedule", () => {
  it("is offered to managers only, on Schedule setup", () => {
    assert.equal(canEditActivities("manager"), true);
    for (const role of ["site_engineer", "contractor", "admin", "pending"]) assert.equal(canEditActivities(role), false);
    const page = source("src/app/dashboard/projects/[projectId]/schedule/page.tsx");
    assert.match(page, /if \(!canEditActivities\(user\.role\)\) redirect/);
    assert.match(page, /<ActivityEditor /);
    assert.equal(editActivitiesUrl("p 1"), "/api/projects/p%201/activities/edit");
  });

  it("turns the saved activities into rows and back", () => {
    const rows = rowsFromActivities(SAVED);
    assert.equal(rows[1].predecessors, "A");
    assert.equal(rows[1].quantity, "");
    const result = editPayload(rows, "import_cpm");
    assert.equal(result.ok, true);
    assert.deepEqual(result.payload.activities[1], {
      code: "B", item_no: "804", work_group: "PART II", description: "Embankment", unit: "cu.m", quantity: null, unit_cost: null,
      amount: 1130612.94, duration_days: 20, predecessors: ["A"], work_setting: null, planned_start: null, planned_finish: null,
    });
    // Dates are sent only when they do not come from CPM.
    assert.equal(datesFromCpm("import_cpm"), true);
    assert.equal(datesFromCpm("import_bars"), false);
    assert.equal(editPayload(rows, "import_bars").payload.activities[0].planned_start, "2025-03-28");
  });

  it("checks the rows before saving", () => {
    const rows = rowsFromActivities(SAVED);
    const change = (index, values) => rows.map((row, at) => (at === index ? { ...row, ...values } : row));
    assert.match(editPayload(change(1, { code: "A" }), "import_cpm").message, /more than once/);
    assert.match(editPayload(change(1, { predecessors: "Z" }), "import_cpm").message, /"Z"/);
    assert.match(editPayload(change(0, { duration_days: "2.5" }), "import_cpm").message, /whole number/);
    assert.match(editPayload(change(0, { amount: "abc" }), "import_cpm").message, /amount/);
    assert.match(editPayload(change(0, { description: " " }), "import_cpm").message, /description/);
    assert.match(editPayload(change(0, { planned_finish: "2025-03-01" }), "import_dates").message, /before the start/);
    assert.equal(editPayload([], "import_cpm").ok, false);
  });

  it("adds rows with a free code and totals the amounts", () => {
    const rows = rowsFromActivities(SAVED);
    const added = blankRow(rows);
    assert.equal(added.code, "N3");
    assert.equal(added.work_group, "PART II");
    assert.equal(parseNumber("1,234.50"), 1234.5);
    assert.equal(parseNumber(""), null);
    assert.ok(Number.isNaN(parseNumber("x")));
    assert.equal(rowsTotal([...rows, { ...added, quantity: "2", unit_cost: "100" }]), 255002.08 + 1130612.94 + 200);
  });
});
