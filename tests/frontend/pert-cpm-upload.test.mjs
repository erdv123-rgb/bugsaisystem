import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { buildPertCpmSubmission, checkPertCpmSubmission, formatFileSize, PERT_CPM_SUBMIT_URL } from "../../src/lib/pert-cpm-upload.ts";
import { EMPTY_PROJECT_FORM, validateNewProject } from "../../src/lib/project-assignment.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const FORM = { ...EMPTY_PROJECT_FORM, name: "Science Building", project_code: "PRJ-1", location: "Tuguegarao City", start_date: "2026-01-05", end_date: "2026-12-20" };
const file = { name: "pert-cpm.pdf" };
// As the form does it: the project rules first, then the file.
const check = (form, chosen) => checkPertCpmSubmission(validateNewProject(form), chosen);

describe("Upload PERT-CPM form (starts a new project)", () => {
  it("needs only the basic project details and the file, not an existing project", () => {
    const checked = check(FORM, file);
    assert.equal(checked.ok, true);
    assert.deepEqual(checked.payload, { project_code: "PRJ-1", name: "Science Building", location: "Tuguegarao City", latitude: null, longitude: null, start_date: "2026-01-05", end_date: "2026-12-20", status: "planning" });
  });

  for (const [field, message] of [["name", "Enter the project name."], ["project_code", "Enter the project code."], ["location", "Enter the project location."], ["start_date", "Choose the start date."], ["end_date", "Choose the end date."]]) {
    it(`requires ${field}`, () => {
      assert.deepEqual(check({ ...FORM, [field]: "" }, file), { ok: false, message });
    });
  }

  it("requires the PERT-CPM file", () => {
    assert.deepEqual(check(FORM, null), { ok: false, message: "Choose the PERT-CPM file." });
  });

  it("keeps latitude and longitude optional but checks them when given", () => {
    assert.equal(check({ ...FORM, latitude: "17.6132", longitude: "121.727" }, file).payload.latitude, 17.6132);
    assert.equal(check({ ...FORM, latitude: "95" }, file).ok, false);
  });

  it("sends the typed details and the original file, leaving out empty optional fields", async () => {
    const original = new Blob([new Uint8Array([37, 80, 68, 70, 0, 255])], { type: "application/pdf" });
    const body = buildPertCpmSubmission(check(FORM, file).payload, original, "pert-cpm.pdf");
    assert.equal(body.get("project_code"), "PRJ-1");
    assert.equal(body.get("status"), "planning");
    assert.equal(body.has("latitude"), false);
    const sent = body.get("file");
    assert.equal(sent.name, "pert-cpm.pdf");
    assert.deepEqual(new Uint8Array(await sent.arrayBuffer()), new Uint8Array([37, 80, 68, 70, 0, 255])); // unchanged bytes
  });

  it("formats file sizes", () => {
    assert.equal(formatFileSize(512), "512 B");
    assert.equal(formatFileSize(2048), "2.0 KB");
  });
});

describe("Upload PERT-CPM placement and wiring", () => {
  it("is on the contractor homepage, above the project list, and needs no project list", () => {
    const page = source("src/app/dashboard/contractor/page.tsx");
    assert.match(page, /<PertCpmUpload \/>/);
    assert.ok(page.indexOf("<PertCpmUpload") < page.indexOf("<ProjectHome"));
  });

  for (const page of ["site-engineer", "manager", "pending", "admin"]) {
    it(`is not shown on the ${page} page`, () => {
      assert.doesNotMatch(source(`src/app/dashboard/${page}/page.tsx`), /PertCpmUpload/);
    });
  }

  it("creates the project through the server proxy and offers to open it", () => {
    const component = source("src/components/PertCpmUpload.tsx");
    assert.equal(PERT_CPM_SUBMIT_URL, "/api/projects/pert-cpm");
    assert.match(component, /requestJson<ProjectDetail>\(PERT_CPM_SUBMIT_URL, \{ method: "POST", body \}/);
    // The button stays clickable on an incomplete form, so the click can show what is missing.
    assert.match(component, /<button type="submit" disabled=\{busy\}>/);
    assert.doesNotMatch(component, /disabled=\{!checked\.ok/);
    assert.match(component, /if \(!checked\.ok\) \{\s*setError\(checked\.message\);/);
    assert.match(component, /checkPertCpmSubmission\(validateNewProject\(form\), file\)/);
    assert.match(component, /router\.refresh\(\)/);
    assert.match(component, /<Link href=\{`\/dashboard\/projects\/\$\{created\.id\}`\}>Open project<\/Link>/);
    assert.doesNotMatch(component, /Select a project|<select value=\{projectId\}/);
    assert.match(source("src/app/api/projects/pert-cpm/route.ts"), /proxyToBackend\("\/api\/v1\/projects\/pert-cpm"/);
  });

  it("asks only for basic project details, never PERT-CPM contents", () => {
    const component = source("src/components/PertCpmUpload.tsx");
    for (const field of ["name", "project_code", "location", "start_date", "end_date", "latitude", "longitude", "status"]) assert.match(component, new RegExp(`field\\("${field}"\\)`));
    assert.doesNotMatch(component, /field\("(activit|critical|duration|cost|schedule)/i);
    assert.equal((component.match(/field\("/g) ?? []).length, 8); // exactly the 8 basic project fields
  });

  it("leaves the official PERT-CPM form untouched", () => {
    assert.doesNotMatch(source("src/components/forms/PertDocument.tsx"), /upload/i);
  });
});
