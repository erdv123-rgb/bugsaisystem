import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { computeCpm } from "../../src/lib/forms/schedule.ts";
import {
  activitiesUrl,
  buildActivityPayload,
  canEditActivities,
  emptyRow,
  parsePredecessors,
  parseProjectActivities,
  plannedDates,
  reviewSchedule,
  rowsFromSaved,
  scheduleSetupUrl,
} from "../../src/lib/project-activities.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const row = (key, values) => ({ ...emptyRow(key), ...values });
const ROWS = [
  row("a", { code: "A", item_no: "1.1", description: "Site clearing and excavation", duration_days: "10", unit: "cu.m", quantity: "100", unit_cost: "50", work_setting: "outdoor" }),
  row("b", { code: "B", description: "Footing and column concrete", duration_days: "5", predecessors: "A", amount: "20,000" }),
  row("c", { code: "C", description: "Electrical rough-in", duration_days: "3", predecessors: "A", work_setting: "indoor" }),
  row("d", { code: "D", description: "Structural works complete", duration_days: "0", predecessors: "B, C" }),
  row("blank", {}),
];
const review = (rows, start = "2026-01-05", end = "2026-12-20") => {
  const built = buildActivityPayload(rows);
  assert.equal(built.ok, true, built.message);
  const cpm = computeCpm(built.activities.map((a) => ({ id: a.code, duration: a.duration_days, predecessors: a.predecessors })));
  return reviewSchedule(built.activities, cpm, start, end);
};

describe("activity entry (contractor-typed, checked again by the backend)", () => {
  it("builds the PUT body from the typed rows, ignoring empty rows", () => {
    const built = buildActivityPayload(ROWS);
    assert.equal(built.ok, true);
    assert.deepEqual(built.activities.map((a) => a.code), ["A", "B", "C", "D"]);
    assert.deepEqual(built.activities[0], {
      code: "A", item_no: "1.1", work_group: null, description: "Site clearing and excavation", duration_days: 10, predecessors: [],
      unit: "cu.m", quantity: 100, unit_cost: 50, amount: 5000, work_setting: "outdoor",
    });
    assert.equal(built.activities[1].amount, 20000); // lump sum
    assert.deepEqual(built.activities[3].predecessors, ["B", "C"]);
    assert.equal(built.activities[3].work_setting, null);
  });

  it("explains the first problem to fix", () => {
    const check = (rows) => buildActivityPayload(rows).message;
    assert.equal(check([emptyRow("x")]), "Enter at least one activity.");
    assert.match(check([row("x", { description: "x", duration_days: "1" })]), /enter an activity code/);
    assert.match(check([row("x", { code: "A B", description: "x", duration_days: "1" })]), /no spaces/);
    assert.match(check([row("x", { code: "A", description: "x", duration_days: "1" }), row("y", { code: "A", description: "y", duration_days: "2" })]), /used more than once/);
    assert.match(check([row("x", { code: "A", duration_days: "1" })]), /enter the activity name/);
    assert.match(check([row("x", { code: "A", description: "x", duration_days: "1.5" })]), /whole days/);
    assert.match(check([row("x", { code: "A", description: "x", duration_days: "-2" })]), /whole days/);
    assert.match(check([row("x", { code: "A", description: "x", duration_days: "1", amount: "-5" })]), /0 or more/);
    assert.match(check([row("x", { code: "A", description: "x", duration_days: "1", quantity: "10", unit_cost: "5", amount: "60" })]), /does not match quantity × unit cost \(50\.00\)/);
  });

  it("reads dependencies separated by commas or spaces", () => {
    assert.deepEqual(parsePredecessors("A, B1  C;A"), ["A", "B1", "C"]);
    assert.deepEqual(parsePredecessors("  "), []);
  });

  it("starts the editor from the saved list", () => {
    const rows = rowsFromSaved([{ code: "A", item_no: null, work_group: "Part A", description: "x", duration_days: 3, predecessors: ["Z", "Y"], unit: null, quantity: null, unit_cost: null, amount: 1500, work_setting: "mixed", planned_start: "2026-01-05", planned_finish: "2026-01-07", total_float: 0, is_critical: true }]);
    assert.deepEqual({ ...rows[0], key: undefined }, { key: undefined, code: "A", item_no: "", work_group: "Part A", description: "x", duration_days: "3", predecessors: "Z, Y", unit: "", quantity: "", unit_cost: "", amount: "1500", work_setting: "mixed" });
  });
});

describe("review before saving (the same CPM and dates as the backend)", () => {
  it("matches the backend's schedule for the same network", () => {
    // The same network is checked in tests/test_project_activities.py.
    const result = review(ROWS);
    assert.equal(result.ok, true);
    assert.equal(result.durationDays, 15);
    assert.equal(result.plannedFinish, "2026-01-19");
    assert.deepEqual(result.criticalPath, ["A", "B", "D"]);
    assert.deepEqual(result.dates.A, { start: "2026-01-05", finish: "2026-01-14", critical: true, totalFloat: 0 });
    assert.deepEqual(result.dates.C, { start: "2026-01-15", finish: "2026-01-17", critical: false, totalFloat: 2 });
    assert.deepEqual(result.dates.D, { start: "2026-01-19", finish: "2026-01-19", critical: true, totalFloat: 0 });
    assert.equal(result.totalAmount, 25000);
    assert.equal(result.withCost, 2);
    assert.equal(result.exceedsEnd, false);
  });

  it("warns, without refusing, when the schedule runs past the project end date", () => {
    const result = review([row("x", { code: "A", description: "Whole building", duration_days: "400" })]);
    assert.equal(result.ok, true);
    assert.deepEqual([result.plannedFinish, result.exceedsEnd, result.daysBeyondEnd], ["2027-02-08", true, 50]);
  });

  it("reports unknown and circular dependencies", () => {
    assert.match(review([row("x", { code: "A", description: "x", duration_days: "1", predecessors: "Z" })]).message, /unknown activity "Z"/);
    assert.match(review([row("x", { code: "A", description: "x", duration_days: "1", predecessors: "B" }), row("y", { code: "B", description: "y", duration_days: "1", predecessors: "A" })]).message, /loop/);
  });

  it("places milestones on the day their predecessors finish", () => {
    assert.deepEqual(plannedDates("2026-01-05", 0, 0), { start: "2026-01-05", finish: "2026-01-05" });
    assert.deepEqual(plannedDates("2026-01-05", 3, 3), { start: "2026-01-07", finish: "2026-01-07" });
    assert.deepEqual(plannedDates("2026-01-05", 0, 3), { start: "2026-01-05", finish: "2026-01-07" });
  });
});

describe("activities on the project page and the editor", () => {
  it("reads the backend's answer and rejects unexpected ones", () => {
    const parsed = parseProjectActivities({ project_id: PROJECT_ID, source: "manual", has_pert_cpm_file: true, entered_by: "pedro", saved_at: "2026-10-10T01:00:00Z", activities: [{ code: "A", planned_start: "2026-01-05" }, { code: 5 }], summary: null });
    assert.equal(parsed.activities.length, 1);
    assert.equal(parsed.source, "manual");
    for (const odd of [null, {}, { project_id: PROJECT_ID }, "text"]) assert.equal(parseProjectActivities(odd), null);
  });

  it("labels the data as entered by the manager, typed in or imported and reviewed", () => {
    const card = source("src/components/ProjectActivities.tsx");
    assert.match(card, /\(typed in, or imported from its Excel\/CSV item table and reviewed before saving\)\. The uploaded file is not changed\./);
    assert.match(card, /summary\.exceeds_end_date && summary\.planned_finish &&/);
    const editor = source("src/components/ActivityEditor.tsx");
    assert.match(editor, /type them in, or import the item table of its Excel or CSV file and review it\. The uploaded file stays unchanged\./);
    assert.doesNotMatch(editor + card, /ocr|extracted from the file automatically|llama/i);
  });

  it("offers editing to managers only, with the original file uploaded first", () => {
    assert.equal(canEditActivities("manager"), true);
    for (const role of ["admin", "site_engineer", "contractor", "pending"]) assert.equal(canEditActivities(role), false, role);
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /<ProjectActivities projectId=\{project\.id\} data=\{activities\} canEdit=\{canEditActivities\(user\.role\)\} \/>/);
    assert.match(source("src/components/ProjectActivities.tsx"), /\{canEdit && data\.has_pert_cpm_file && \(/);
    const editorPage = source("src/app/dashboard/projects/[projectId]/schedule/page.tsx");
    assert.match(editorPage, /if \(user\.role === "pending"\) redirect\("\/dashboard\/pending"\)/);
    assert.match(editorPage, /if \(!canEditActivities\(user\.role\)\) redirect\(`\/dashboard\/projects\/\$\{project\.id\}`\)/);
    assert.match(editorPage, /project\.pert_cpm \? \(/);
    assert.match(editorPage, /<ActivityEditor/);
  });

  it("keeps the project page read-only: the editor is on Schedule setup", () => {
    assert.equal(scheduleSetupUrl(PROJECT_ID), `/dashboard/projects/${PROJECT_ID}/schedule`);
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    const card = source("src/components/ProjectActivities.tsx");
    assert.doesNotMatch(page + card, /ActivityEditor|<input|<select|<textarea|method: "PUT"/);
    assert.match(card, /const editUrl = scheduleSetupUrl\(projectId\);/);
    assert.match(card, /\{activities\.length \? "Edit schedule" : "Set up schedule"\}/);
    // Old links to the editor lead to Schedule setup.
    assert.match(source("src/app/dashboard/projects/[projectId]/activities/page.tsx"), /redirect\(`\/dashboard\/projects\/\$\{projectId\}\/schedule`\)/);
  });

  it("saves through this app's server route with one PUT of the whole list", () => {
    assert.equal(activitiesUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/activities`);
    const route = source("src/app/api/projects/[projectId]/activities/route.ts");
    assert.match(route, /if \(!isUuid\(projectId\)\) return notFound\(\);/);
    assert.match(route, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/activities`, \{\s*method: "PUT"/);
    const editor = source("src/components/ActivityEditor.tsx");
    assert.equal((editor.match(/method: "PUT"/g) ?? []).length, 1);
    assert.match(editor, /body: JSON\.stringify\(\{ activities: built\.activities \}\)/);
    // The original file is only linked for reference.
    assert.match(editor, /<a href=\{originalFileUrl\} target="_blank" rel="noopener">Open the original PERT-CPM file<\/a>/);
  });

  it("shows why Save is unavailable instead of a silent disabled button", () => {
    const editor = source("src/components/ActivityEditor.tsx");
    assert.match(editor, /<p className="pa-problem" role="status">\{problem\}<\/p>/);
    assert.match(editor, /disabled=\{busy \|\| Boolean\(problem\)\}/);
  });
});
