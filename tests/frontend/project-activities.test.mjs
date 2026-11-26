import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { computeCpm } from "../../src/lib/forms/schedule.ts";
import {
  activitiesUrl,
  canEditActivities,
  floatLabel,
  parseProjectActivities,
  SCHEDULE_SOURCE_LABELS,
  scheduleSetupUrl,
} from "../../src/lib/project-activities.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const exists = (path) => existsSync(new URL(`../../${path}`, import.meta.url));
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";

describe("the official form's CPM (the backend computes the same for imported dependencies)", () => {
  it("matches the backend's schedule for the same network", () => {
    // The same network is checked in tests/test_project_activities.py.
    const cpm = computeCpm([
      { id: "A", duration: 10, predecessors: [] }, { id: "B", duration: 5, predecessors: ["A"] },
      { id: "C", duration: 3, predecessors: ["A"] }, { id: "D", duration: 0, predecessors: ["B", "C"] },
    ]);
    assert.equal(cpm.ok, true);
    assert.equal(cpm.projectDuration, 15);
    assert.deepEqual(Object.fromEntries(Object.entries(cpm.timings).map(([code, t]) => [code, t.totalFloat])), { A: 0, B: 0, C: 2, D: 0 });
  });
});

describe("activities on the project page", () => {
  it("reads the backend's answer, with float and the critical path possibly not available", () => {
    const parsed = parseProjectActivities({
      project_id: PROJECT_ID, source: "import_bars", has_pert_cpm_file: true, entered_by: "ana", saved_at: "2026-10-10T01:00:00Z",
      activities: [{ code: "1.1", planned_start: "2025-03-28", total_float: null, is_critical: false }, { code: 5 }],
      summary: { activity_count: 1, critical_path: null },
    });
    assert.equal(parsed.activities.length, 1);
    assert.equal(parsed.source, "import_bars");
    assert.equal(parsed.activities[0].total_float, null);
    assert.equal(parsed.summary.critical_path, null);
    assert.equal(parseProjectActivities({ project_id: PROJECT_ID, source: "typed", activities: [] }).source, null);
    for (const odd of [null, {}, { project_id: PROJECT_ID }, "text"]) assert.equal(parseProjectActivities(odd), null);
  });

  it("shows float, or n/a without dependencies", () => {
    assert.equal(floatLabel({ total_float: 0, is_critical: true }), "Critical");
    assert.equal(floatLabel({ total_float: 2, is_critical: false }), "2 days");
    assert.equal(floatLabel({ total_float: null, is_critical: false }), "n/a");
  });

  it("says where the planned dates came from", () => {
    assert.match(SCHEDULE_SOURCE_LABELS.import_cpm, /CPM from its predecessors and No\. of Days/);
    assert.match(SCHEDULE_SOURCE_LABELS.import_dates, /Start and Finish columns/);
    assert.match(SCHEDULE_SOURCE_LABELS.import_bars, /bar chart/);
    const sheet = source("src/components/PertCpmProgress.tsx");
    assert.match(sheet, /SCHEDULE_SOURCE_LABELS\[sheet\.schedule_source as ScheduleSource\]/);
    assert.match(source("src/components/ScheduleImport.tsx"), /<td>\{floatLabel\(activity\)\}<\/td>/); // float in the import preview
  });

  it("offers Schedule setup to managers only, and only while no schedule could be read from the baseline", () => {
    assert.equal(canEditActivities("manager"), true);
    for (const role of ["admin", "site_engineer", "contractor", "pending"]) assert.equal(canEditActivities(role), false, role);
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /<PertCpmProgress projectId=\{project\.id\} sheet=\{sheet\} canSetUp=\{canEditActivities\(user\.role\) && project\.pert_cpm !== null\} \/>/);
    const sheet = source("src/components/PertCpmProgress.tsx");
    // The schedule is read when the baseline is uploaded: no "Re-import schedule" once it exists.
    assert.match(sheet, /const setup = blank && canSetUp && sheet\.has_baseline && \(/);
    assert.doesNotMatch(sheet, /Re-import schedule/);
    assert.match(sheet, /Its schedule is read automatically when the manager uploads the PERT-CPM Excel \(\.xlsx\) or CSV file\./);
    assert.match(sheet, /sheet\.schedule_problem \?\?/); // the backend says why none was read
    assert.match(source("src/components/PertCpmBaselineUpload.tsx"), /its schedule is read from it when it is an Excel \(\.xlsx\) or CSV file/);
    const setup = source("src/app/dashboard/projects/[projectId]/schedule/page.tsx");
    assert.match(setup, /if \(user\.role === "pending"\) redirect\("\/dashboard\/pending"\)/);
    assert.match(setup, /if \(!canEditActivities\(user\.role\)\) redirect\(`\/dashboard\/projects\/\$\{project\.id\}`\)/);
    assert.match(setup, /project\.pert_cpm \? \(/);
    assert.match(setup, /<ScheduleImport/);
    assert.equal(activitiesUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/activities`);
    assert.equal(scheduleSetupUrl(PROJECT_ID), `/dashboard/projects/${PROJECT_ID}/schedule`);
    // Old links to the editor lead to Schedule setup.
    assert.match(source("src/app/dashboard/projects/[projectId]/activities/page.tsx"), /redirect\(`\/dashboard\/projects\/\$\{projectId\}\/schedule`\)/);
  });
});

describe("editing only on the manager's Schedule setup", () => {
  it("offers the activity editor only on Schedule setup, which only managers can open", () => {
    assert.equal(exists("src/components/ProjectActivities.tsx"), false); // the PERT-CPM progress sheet replaces it
    assert.doesNotMatch(source("src/app/dashboard/projects/[projectId]/page.tsx"), /ProjectActivities|loadProjectActivities/);
    const setupPage = source("src/app/dashboard/projects/[projectId]/schedule/page.tsx");
    assert.match(setupPage, /if \(!canEditActivities\(user\.role\)\) redirect/);
    assert.match(setupPage, /<ActivityEditor /);
    for (const path of ["src/app/dashboard/projects/[projectId]/page.tsx", "src/components/PertCpmProgress.tsx"]) {
      assert.doesNotMatch(source(path), /ActivityEditor|Add activity|<textarea/, path);
    }
  });

  it("offers no field to type an activity on Schedule setup or the project page", () => {
    const setup = source("src/components/ScheduleImport.tsx");
    // The only input is the file picker; there is no add, edit or delete of rows.
    assert.deepEqual(setup.match(/<input [^>]*type="[a-z]+"/g), ['<input type="file"']);
    assert.doesNotMatch(setup, /<select|<textarea|contentEditable|Add activity|Remove|setRows|emptyRow/);
    const sheet = source("src/components/PertCpmProgress.tsx");
    assert.doesNotMatch(source("src/app/dashboard/projects/[projectId]/page.tsx") + sheet, /<input|<select|<textarea|method: "PUT"/);
  });

  it("forwards the save to the backend, which accepts only the previewed file", () => {
    const route = source("src/app/api/projects/[projectId]/activities/route.ts");
    assert.match(route, /if \(!isUuid\(projectId\)\) return notFound\(\);/);
    assert.match(route, /proxyToBackend\(\s*`\/api\/v1\/projects\/\$\{projectId\}\/activities`,\s*\{ method: "PUT", body: await request\.formData\(\) \}/);
    assert.doesNotMatch(route, /application\/json/);
  });
});
