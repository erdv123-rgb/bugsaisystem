import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { assignmentAccess, EMPTY_PROJECT_FORM, userLabel, validateNewProject } from "../../src/lib/project-assignment.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const VALID = { ...EMPTY_PROJECT_FORM, project_code: " PRJ-1 ", name: " Science Building ", location: " Tuguegarao ", start_date: "2026-01-05", end_date: "2026-12-20" };

describe("project assignment access (what the page offers; the backend still decides)", () => {
  it("gives managers every project, project creation and member management", () => {
    assert.equal(assignmentAccess("manager"), "all");
  });

  it("shows site engineers the members of their own projects, read-only", () => {
    assert.equal(assignmentAccess("site_engineer"), "view");
    const panel = source("src/components/ProjectAssignment.tsx");
    assert.match(panel, /const manage = access === "all";/);
    assert.match(panel, /\{manage && <button type="button" className="button-quiet" onClick=\{\(\) => removeMember\(member\)\}/);
    assert.match(panel, /\{manage \? \(\s*<>\s*<h3>Add member<\/h3>/);
    // Site engineers never ask for the assignable users (the backend refuses them).
    assert.match(panel, /manage \? requestJson<AssignableUser\[\]>\(`\/api\/projects\/\$\{projectId\}\/assignable-users`/);
  });

  it("gives the admin, contractors and pending users no assignment page", () => {
    for (const role of ["admin", "contractor", "pending", "unknown"]) assert.equal(assignmentAccess(role), "none", role);
    const page = source("src/app/dashboard/projects/assign/page.tsx");
    assert.match(page, /if \(!canOpenProjects\(user\.role\)\) redirect\("\/dashboard"\);/);
  });
});

describe("member labels", () => {
  it("shows the name with the username, or the username alone", () => {
    assert.equal(userLabel({ username: "juan", name: "Juan Dela Cruz" }), "Juan Dela Cruz (juan)");
    assert.equal(userLabel({ username: "juan", name: null }), "juan");
    assert.equal(userLabel({ username: "juan", name: "  " }), "juan");
  });
});

describe("create project form", () => {
  it("builds the POST /projects body with trimmed text and optional coordinates", () => {
    assert.deepEqual(validateNewProject(VALID), {
      ok: true,
      payload: { project_code: "PRJ-1", name: "Science Building", location: "Tuguegarao", latitude: null, longitude: null, start_date: "2026-01-05", end_date: "2026-12-20", status: "planning" },
    });
    const withCoordinates = validateNewProject({ ...VALID, latitude: "17.61", longitude: "121.73", status: "ongoing" });
    assert.equal(withCoordinates.ok, true);
    assert.equal(withCoordinates.payload.latitude, 17.61);
    assert.equal(withCoordinates.payload.status, "ongoing");
  });

  for (const [field, message] of [
    ["project_code", "Enter the project code."],
    ["name", "Enter the project name."],
    ["location", "Enter the project location."],
    ["start_date", "Choose the start date."],
    ["end_date", "Choose the end date."],
  ]) {
    it(`requires ${field}`, () => {
      assert.deepEqual(validateNewProject({ ...VALID, [field]: "  ".slice(field.includes("date") ? 2 : 0) }), { ok: false, message });
    });
  }

  it("rejects an end date before the start date", () => {
    assert.equal(validateNewProject({ ...VALID, end_date: "2026-01-04" }).message, "The end date cannot be before the start date.");
  });

  it("rejects coordinates out of range or not numbers", () => {
    assert.equal(validateNewProject({ ...VALID, latitude: "91" }).ok, false);
    assert.equal(validateNewProject({ ...VALID, longitude: "east" }).ok, false);
  });

  it("only allows the backend's project statuses", () => {
    assert.equal(validateNewProject({ ...VALID, status: "paused" }).message, "Choose a project status.");
  });
});

describe("project assignment page", () => {
  const page = source("src/app/dashboard/projects/assign/page.tsx");
  const component = source("src/components/ProjectAssignment.tsx");

  it("sends pending users to their page and gives contractors no assignment controls", () => {
    assert.match(page, /if \(user\.role === "pending"\) redirect\("\/dashboard\/pending"\)/);
    const noAccess = page.slice(page.indexOf('if (access === "none")'), page.indexOf("const result"));
    assert.match(noAccess, /No assignment access/);
    assert.doesNotMatch(noAccess, /ProjectAssignment/);
  });

  it("loads every project for admin/manager and own projects for site engineers", () => {
    assert.match(page, /access === "all" \? await loadAllProjects\(\) : await loadMyProjects\(\)/);
    assert.match(source("src/lib/projects.ts"), /proxyToBackend\("\/api\/v1\/projects"\)/);
  });

  it("selects a project and loads its members and assignable users", () => {
    assert.match(component, /onClick=\{\(\) => selectProject\(project\.id\)\}/);
    assert.match(component, /`\/api\/projects\/\$\{projectId\}\/members`/);
    assert.match(component, /`\/api\/projects\/\$\{projectId\}\/assignable-users`/);
  });

  it("adds a member through the existing endpoint with the returned user_id", () => {
    assert.match(component, /`\/api\/projects\/\$\{selected\.id\}\/members`,\s*\{ method: "POST"/);
    assert.match(component, /JSON\.stringify\(\{ user_id: user\.user_id \}\)/);
  });

  it("removes a member through the existing endpoint", () => {
    assert.match(component, /`\/api\/projects\/\$\{selected\.id\}\/members\/\$\{member\.user_id\}`, \{ method: "DELETE" \}/);
  });

  it("offers project creation to admins and managers only", () => {
    assert.match(component, /\{access === "all" && \(\s*<section className="assign-panel" aria-label="Create project">/);
    // With or without the manager's PERT-CPM file (see pert-cpm-upload.test.mjs).
    assert.match(component, /const request = createProjectRequest\(checked\.payload, withFile\);/);
  });

  it("never shows user IDs as text", () => {
    assert.doesNotMatch(component, />\{[a-z]+\.user_id\}</);
    assert.match(component, /\{userLabel\(user\)\} — \{roleLabel\(user\.role\)\}/);
  });

  it("forwards to the backend only well-formed project and user IDs", () => {
    for (const route of ["members/route.ts", "members/[userId]/route.ts", "assignable-users/route.ts"]) {
      const code = source(`src/app/api/projects/[projectId]/${route}`);
      assert.match(code, /isUuid\(projectId\)/, route);
      assert.match(code, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\//, route);
    }
    assert.match(source("src/app/api/projects/[projectId]/members/[userId]/route.ts"), /isUuid\(userId\)/);
  });
});

describe("unchanged pages", () => {
  it("keeps the project homepage, without the former contractor PERT-CPM upload", () => {
    const contractor = source("src/app/dashboard/contractor/page.tsx");
    assert.doesNotMatch(contractor, /PertCpmUpload/);
    assert.match(contractor, /<ProjectHome access="projects"/);
    assert.doesNotMatch(source("src/components/ProjectHome.tsx"), /ProjectAssignment|projects\/assign/);
  });

  it("keeps the admin dashboard on its own console", () => {
    const admin = source("src/app/dashboard/admin/page.tsx");
    assert.match(admin, /AdminConsole/);
    assert.doesNotMatch(admin, /ProjectAssignment/);
  });
});
