import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  afterDeletionPath,
  canDeleteProjects,
  confirmsDeletion,
  deletedMessage,
  deletionLines,
  deletionSummaryUrl,
  parseDeletionSummary,
  projectUrl,
} from "../../src/lib/project-deletion.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const ID = "11111111-1111-4111-8111-111111111111";

describe("deleting a project (managers only; the backend checks again)", () => {
  it("is offered to managers only", () => {
    assert.equal(canDeleteProjects("manager"), true);
    for (const role of ["admin", "site_engineer", "contractor", "pending"]) assert.equal(canDeleteProjects(role), false, role);
  });

  it("enables Delete only for the exact project code", () => {
    assert.equal(confirmsDeletion("PRJ-001", "PRJ-001"), true);
    assert.equal(confirmsDeletion("  PRJ-001 ", "PRJ-001"), true); // surrounding spaces only
    assert.equal(confirmsDeletion("prj-001", "PRJ-001"), false); // case-sensitive
    assert.equal(confirmsDeletion("PRJ-00", "PRJ-001"), false);
    assert.equal(confirmsDeletion("", "PRJ-001"), false);
    assert.equal(confirmsDeletion("", ""), false);
  });

  it("lists every kind of data that will be removed", () => {
    const lines = deletionLines({
      members: 2, documents: 3, "PERT-CPM revisions": 1, activities: 12, "daily logbooks": 1, "logbook links": 2,
      "logbook link history": 4, "logbook line matches": 5, "schedule periods": 10, "progress status": 1, alerts: 2, letters: 1,
      notifications: 3, memoranda: 2, "weekly reports": 4, "monthly reports": 2, "contract changes": 1, "SWA uploads": 2,
    });
    assert.deepEqual(lines, [
      "2 members", "3 PERT-CPM and logbook files", "1 PERT-CPM revision", "12 PERT-CPM activities", "1 daily logbook",
      "2 logbook links (recorded progress)", "4 logbook link changes", "5 automatic line matches", "10 schedule periods",
      "1 stored progress status", "2 manager alerts", "1 letter", "3 contractor notifications", "2 memoranda (drafts and sent)",
      "4 Weekly Accomplishment Reports", "2 Monthly Progress Reports", "1 contract change", "2 uploaded SWAs",
    ]);
    assert.equal(deletionLines({ memoranda: 1 }).at(-5), "1 memorandum (draft or sent)");
    assert.equal(deletionLines({ "weekly reports": 1 }).at(-4), "1 Weekly Accomplishment Report");
    assert.equal(deletionLines({}).length, 18); // missing kinds are shown as 0
    assert.equal(deletionLines({})[0], "0 members");
  });

  it("reads the summary and the message after deleting", () => {
    assert.deepEqual(parseDeletionSummary({ project_id: ID, project_code: "PRJ-1", project_name: "Dorm", counts: { members: 2, bad: "x" } }), {
      project_id: ID, project_code: "PRJ-1", project_name: "Dorm", counts: { members: 2 },
    });
    assert.equal(parseDeletionSummary({ project_id: ID }), null);
    assert.equal(afterDeletionPath("PRJ 1/A"), "/dashboard/projects/assign?deleted=PRJ%201%2FA");
    assert.equal(deletedMessage("PRJ-001"), "Project PRJ-001 was deleted.");
    assert.equal(deletedMessage(undefined), null);
    assert.equal(deletedMessage(["a", "b"]), null);
    assert.equal(deletedMessage(""), null);
    assert.equal(deletedMessage("x".repeat(51)), null);
    assert.equal(deletedMessage("bad\ncode"), null);
  });

  it("uses this app's server routes with ID checks", () => {
    assert.equal(deletionSummaryUrl(ID), `/api/projects/${ID}/deletion-summary`);
    assert.equal(projectUrl(ID), `/api/projects/${ID}`);
    const remove = source("src/app/api/projects/[projectId]/route.ts");
    assert.match(remove, /if \(!isUuid\(projectId\)\)/);
    assert.match(remove, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}`, \{ method: "DELETE" \}\)/);
    assert.doesNotMatch(remove, /export async function (GET|PUT|POST|PATCH)\(/);
    assert.match(source("src/app/api/projects/[projectId]/deletion-summary/route.ts"), /\/deletion-summary`\)/);
  });

  it("shows the button to managers on the project page and in the project list, with a typed-code dialog", () => {
    // On the project pages: "Delete project…" at the bottom of the project sidebar, managers only.
    const projectLayout = source("src/app/dashboard/projects/[projectId]/layout.tsx");
    assert.match(projectLayout, /canDelete=\{canDeleteProjects\(user\.role\)\}/);
    const sidebar = source("src/components/ProjectSidebar.tsx");
    assert.match(sidebar, /\{canDelete && <div><DeleteProjectButton /);
    assert.match(sidebar, /label="Delete project…"/);
    assert.doesNotMatch(source("src/app/dashboard/projects/[projectId]/page.tsx"), /DeleteProjectButton/); // only one
    const list = source("src/app/dashboard/projects/assign/page.tsx");
    assert.match(list, /canDelete=\{canDeleteProjects\(user\.role\)\}/);
    assert.match(list, /const message = deletedMessage\(deleted\);/);
    // In a div: the button's <dialog> holds block content, which a <p> may not contain (hydration error).
    assert.match(source("src/components/ProjectAssignment.tsx"), /\{canDelete && <div className="assign-delete"><DeleteProjectButton/);
    const dialog = source("src/components/DeleteProjectButton.tsx");
    assert.match(dialog, /const ready = summary !== null && confirmsDeletion\(typed, projectCode\);/);
    assert.match(dialog, /disabled=\{!ready \|\| busy !== ""\}/);
    assert.match(dialog, /router\.push\(afterDeletionPath\(projectCode\)\)/);
  });
});
