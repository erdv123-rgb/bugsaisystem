import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { canEditLogbooks, canViewLogbooks } from "../../src/lib/daily-logbooks.ts";
import { canUploadRevision } from "../../src/lib/dashboard-feeds.ts";
import { canUploadPertCpm } from "../../src/lib/pert-cpm-upload.ts";
import { progressSummary } from "../../src/lib/progress.ts";
import { canEditActivities } from "../../src/lib/project-activities.ts";
import { canDeleteProjects } from "../../src/lib/project-deletion.ts";
import { canEditProjectLocation } from "../../src/lib/project-location.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROGRESS = {
  available: true, as_of: "2026-10-20", weighting: "duration", planned_percent: 40, actual_percent: 30, slippage: -10, status: "behind",
  thresholds: { far_ahead: 15, ahead: 5, behind: -5, critical: -15 }, verified_logbooks: 3, last_verified_date: "2026-10-19", activities: [], curve: [],
};

describe("contractors only view (the backend refuses every write)", () => {
  it("are offered no upload, edit, location, delete or logbook action", () => {
    for (const can of [canUploadPertCpm, canUploadRevision, canEditActivities, canEditProjectLocation, canDeleteProjects, canEditLogbooks, canViewLogbooks]) {
      assert.equal(can("contractor"), false, can.name);
    }
    // Daily logbooks are for managers and site engineers; the admin sees no project data.
    for (const role of ["manager", "site_engineer"]) assert.equal(canViewLogbooks(role), true, role);
    assert.equal(canViewLogbooks("admin"), false);
  });

  it("see no daily logbooks: the project page hides the section and the logbook pages send them back", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    // Only roles whose sidebar has "Site logs" may open that section (a typed URL shows Overview).
    assert.match(source("src/lib/project-sections.ts"), /siteLogs: canViewLogbooks\(role\)/);
    assert.match(page, /const section = resolveSection\(\(await searchParams\)\.section, groups\);/);
    assert.match(page, /\{section === "site-logs" && <SiteLogsSection /);
    assert.match(page, /<section id="site-logs" className="pd-card pd-anchor" aria-label="Site logs">/);
    for (const path of ["src/app/dashboard/projects/[projectId]/logbooks/page.tsx", "src/app/dashboard/projects/[projectId]/logbooks/[logbookId]/page.tsx"]) {
      assert.match(source(path), /if \(!canViewLogbooks\(user\.role\)\) redirect\(`\/dashboard\/projects\/\$\{projectId\}`\);/, path);
    }
  });

  it("still see the progress card, the schedule, the revisions and the weather on the project page", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    for (const part of [/<ProjectProgress progress=\{progress\} projectId=\{project\.id\}>/, /<PertCpmProgress projectId/, /<PertCpmRevisions/, /<ProjectWeather weather=\{weather\}/, /<PertCpmViewer projectId/]) {
      assert.match(page, part);
    }
  });
});

describe("progress on the contractor's project cards", () => {
  it("summarizes the status, planned, actual and slippage", () => {
    assert.deepEqual(progressSummary(PROGRESS), { text: "Behind schedule · planned 40% · actual 30% · slippage −10", status: "behind" });
  });

  it("says when there is nothing to show instead of filling it in", () => {
    assert.deepEqual(progressSummary({ ...PROGRESS, available: false, actual_percent: null, slippage: null, status: null }), { text: "Progress not available yet", status: null });
    assert.deepEqual(progressSummary({ error: "x" }), { text: "Progress could not be loaded", status: null });
  });

  it("is loaded per project on every role's homepage (manager, site engineer, contractor)", () => {
    const home = source("src/components/ProjectHome.tsx");
    assert.match(home, /<ProjectCard project=\{project\} progress=\{progress\?\.\[project\.id\]\} \/>/);
    assert.match(home, /const summary = progress \? progressSummary\(progress\) : \{ text: "Progress not available yet", status: null \};/);
    for (const page of ["manager", "site-engineer", "contractor"]) {
      const text = source(`src/app/dashboard/${page}/page.tsx`);
      assert.match(text, /const progress = await loadProgressByProject\(projects, /, page);
      assert.match(text, /progress=\{progress\}/, page);
    }
    assert.match(source("src/lib/projects.ts"), /loadProjectProgress\(project\.id, asOf\)/);
  });
});
