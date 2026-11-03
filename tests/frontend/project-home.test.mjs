import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { filterProjects, formatProjectDate, projectStatusLabel } from "../../src/lib/project-home.ts";

const project = (name, extra = {}) => ({
  id: name, project_code: `CODE-${name}`, name, location: "", latitude: null, longitude: null,
  start_date: "2026-01-26", end_date: "2026-06-14", status: "ongoing", created_at: "", updated_at: "", ...extra,
});
const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

describe("project homepage search", () => {
  const projects = [project("Science Hospital Annex"), project("Gymnasium Roofing"), project("hospital parking")];

  it("shows every project when the search is empty or blank", () => {
    assert.deepEqual(filterProjects(projects, ""), projects);
    assert.deepEqual(filterProjects(projects, "   "), projects);
  });

  it("matches project names case-insensitively, ignoring surrounding spaces", () => {
    assert.deepEqual(filterProjects(projects, " HOSPITAL ").map((p) => p.name), ["Science Hospital Annex", "hospital parking"]);
  });

  it("searches names only, not codes", () => {
    assert.deepEqual(filterProjects(projects, "CODE-"), []);
  });

  it("never adds projects: the result is always a subset of the user's projects", () => {
    assert.deepEqual(filterProjects([], "hospital"), []);
  });
});

describe("project card values", () => {
  it("labels every project status", () => {
    assert.deepEqual(["planning", "ongoing", "on_hold", "completed", "cancelled"].map(projectStatusLabel), ["Planning", "Ongoing", "On hold", "Completed", "Cancelled"]);
  });

  it("formats dates as calendar dates (no time-zone shift)", () => {
    assert.equal(formatProjectDate("2026-01-26"), "Jan 26, 2026");
    assert.equal(formatProjectDate("2026-12-01"), "Dec 1, 2026");
    assert.equal(formatProjectDate("not a date"), "not a date");
  });
});

describe("project homepage pages", () => {
  it("manager home shows every project from GET /projects (managers open all projects)", () => {
    const page = source("src/app/dashboard/manager/page.tsx");
    assert.match(page, /loadDashboard\("manager"\)/, "role check kept");
    assert.match(page, /loadAllProjects\(\)/);
    assert.doesNotMatch(page, /loadMyProjects/);
    assert.match(page, /<ProjectHome access="projects"/);
    assert.doesNotMatch(page, /DocumentWorkspace/);
  });

  for (const role of ["site-engineer", "contractor"]) {
    it(`${role} home shows its own projects from GET /projects/me`, () => {
      const page = source(`src/app/dashboard/${role}/page.tsx`);
      assert.match(page, new RegExp(`loadDashboard\\("${role}"\\)`), "role check kept");
      assert.match(page, /loadMyProjects\(\)/);
      assert.match(page, /<ProjectHome access="projects"/);
      assert.doesNotMatch(page, /DocumentWorkspace/);
    });
  }

  it("pending home shows the no-access state without requesting projects", () => {
    const page = source("src/app/dashboard/pending/page.tsx");
    assert.match(page, /<ProjectHome access="none" \/>/);
    assert.doesNotMatch(page, /loadMyProjects|projects\/me|DocumentWorkspace/);
  });

  it("loads projects only through the existing endpoint", () => {
    assert.match(source("src/lib/projects.ts"), /proxyToBackend\("\/api\/v1\/projects\/me"\)/);
  });

  it("shows no invented contractor companies or progress values", () => {
    const home = source("src/components/ProjectHome.tsx");
    assert.match(home, /No contractor companies available yet\./);
    assert.match(home, /Progress not available yet/);
    assert.doesNotMatch(home, /<progress|role="progressbar"|%<\//);
  });

  it("keeps the admin dashboard as it was", () => {
    const page = source("src/app/dashboard/admin/page.tsx");
    assert.match(page, /AdminConsole/);
    assert.doesNotMatch(page, /DocumentWorkspace/);
    assert.doesNotMatch(page, /ProjectHome/);
  });
});
