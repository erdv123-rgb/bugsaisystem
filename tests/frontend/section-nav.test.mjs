import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { projectSections } from "../../src/lib/section-nav.ts";

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
describe("the project page's section bar", () => {
  const all = { swa: true, weatherNotes: true, memoranda: true, reports: true, siteLogs: true };
  it("lists only the sections the user sees, in page order", () => {
    assert.deepEqual(projectSections(all).map((s) => s.id),
      ["overview", "pert-cpm", "progress", "weather", "swa", "weather-notes", "revisions", "memoranda", "reports", "site-logs"]);
    assert.deepEqual(projectSections({ swa: false, weatherNotes: false, memoranda: false, reports: false, siteLogs: false }).map((s) => s.id),
      ["overview", "pert-cpm", "progress", "weather", "revisions"]);
  });

  it("has a target on the page for every section", () => {
    const page = read("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /<ProjectSectionNav sections=\{sections\} \/>/);
    for (const { id } of projectSections(all)) assert.match(page, new RegExp(`id="${id}"`), id);
  });

  it("goes with a back-to-top button on every signed-in page", () => {
    assert.match(read("src/app/dashboard/layout.tsx"), /<BackToTop \/>/);
  });
});

describe("no breadcrumbs", () => {
  it("the project pages keep only their back buttons", () => {
    for (const page of ["page.tsx", "logbooks/page.tsx", "logbooks/[logbookId]/page.tsx", "schedule/page.tsx"]) {
      assert.doesNotMatch(read(`src/app/dashboard/projects/[projectId]/${page}`), /Breadcrumbs/, page);
    }
  });
});
