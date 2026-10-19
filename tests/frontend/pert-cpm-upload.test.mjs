import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  baselineUploadUrl,
  buildBaselineUpload,
  buildPertCpmSubmission,
  canUploadPertCpm,
  createProjectRequest,
  formatFileSize,
  PERT_CPM_SUBMIT_URL,
  PROJECTS_URL,
} from "../../src/lib/pert-cpm-upload.ts";
import { EMPTY_PROJECT_FORM, validateNewProject } from "../../src/lib/project-assignment.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const exists = (path) => existsSync(new URL(`../../${path}`, import.meta.url));
const FORM = { ...EMPTY_PROJECT_FORM, name: "Science Building", project_code: "PRJ-1", location: "Tuguegarao City", start_date: "2026-01-05", end_date: "2026-12-20" };
const ID = "11111111-1111-4111-8111-111111111111";
const BYTES = [37, 80, 68, 70, 0, 255];

describe("PERT-CPM uploads (managers only; the backend checks again)", () => {
  it("are offered to managers only", () => {
    assert.equal(canUploadPertCpm("manager"), true);
    for (const role of ["admin", "site_engineer", "contractor", "pending"]) assert.equal(canUploadPertCpm(role), false, role);
  });

  it("create the project and its baseline in one request when a file is chosen", async () => {
    const payload = validateNewProject(FORM).payload;
    const file = new File([new Uint8Array(BYTES)], "pert-cpm.pdf", { type: "application/pdf" });
    const request = createProjectRequest(payload, file);
    assert.equal(request.url, PERT_CPM_SUBMIT_URL);
    assert.equal(request.url, "/api/projects/pert-cpm");
    assert.equal(request.init.method, "POST");
    assert.equal(request.init.body.get("project_code"), "PRJ-1");
    assert.equal(request.init.body.has("latitude"), false); // empty optional fields are left out
    const sent = request.init.body.get("file");
    assert.equal(sent.name, "pert-cpm.pdf");
    assert.deepEqual(new Uint8Array(await sent.arrayBuffer()), new Uint8Array(BYTES)); // unchanged bytes
  });

  it("create the project only when no file is chosen (the baseline can follow later)", () => {
    const payload = validateNewProject(FORM).payload;
    const request = createProjectRequest(payload, null);
    assert.equal(request.url, PROJECTS_URL);
    assert.equal(request.init.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(request.init.body), payload);
  });

  it("send the typed details and the original file, leaving out empty optional fields", async () => {
    const original = new Blob([new Uint8Array(BYTES)], { type: "application/pdf" });
    const body = buildPertCpmSubmission(validateNewProject(FORM).payload, original, "pert-cpm.pdf");
    assert.equal(body.get("status"), "planning");
    assert.equal(body.has("longitude"), false);
    assert.deepEqual(new Uint8Array(await body.get("file").arrayBuffer()), new Uint8Array(BYTES));
  });

  it("upload a later baseline to the project's documents route as a PERT-CPM", async () => {
    assert.equal(baselineUploadUrl(ID), `/api/projects/${ID}/documents`);
    const body = buildBaselineUpload(new Blob([new Uint8Array(BYTES)]), "plan.pdf");
    assert.equal(body.get("document_type"), "pert_cpm");
    assert.equal(body.get("file").name, "plan.pdf");
  });

  it("formats file sizes", () => {
    assert.equal(formatFileSize(512), "512 B");
    assert.equal(formatFileSize(2048), "2.0 KB");
  });
});

describe("PERT-CPM upload placement and wiring", () => {
  it("is in the manager's Create project form, with the file optional", () => {
    const form = source("src/components/ProjectAssignment.tsx");
    assert.match(form, /\{canUploadPertCpm && \(\s*<label className="assign-wide">PERT-CPM file \(optional\)/);
    assert.match(form, /const withFile = canUploadPertCpm \? file : null;\s*const request = createProjectRequest\(checked\.payload, withFile\);/);
    assert.match(form, /requestJson<ProjectSummary>\(request\.url, request\.init, "The project could not be created\."\)/);
    // Coordinates are a location: managers only.
    assert.match(form, /\{canSetLocation && \(\s*<>\s*<label>Latitude/);
    const page = source("src/app/dashboard/projects/assign/page.tsx");
    assert.match(page, /canUploadPertCpm=\{canUploadPertCpm\(user\.role\)\}/);
    assert.match(page, /canSetLocation=\{canEditProjectLocation\(user\.role\)\}/);
  });

  it("offers the baseline upload on the project page to managers while there is none", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /\{canUploadPertCpm\(user\.role\) && <PertCpmBaselineUpload projectId=\{project\.id\} \/>\}/);
    const viewer = source("src/components/PertCpmViewer.tsx");
    assert.match(viewer, /\{children \?\? <p>The manager uploads the contractor&apos;s PERT-CPM after verifying it\./);
    const upload = source("src/components/PertCpmBaselineUpload.tsx");
    assert.match(upload, /requestJson<unknown>\(baselineUploadUrl\(projectId\), \{ method: "POST", body: buildBaselineUpload\(file, file\.name\) \}/);
    assert.match(upload, /router\.refresh\(\)/);
    assert.match(source("src/app/api/projects/[projectId]/documents/route.ts"), /proxyToBackend\(\s*`\/api\/v1\/projects\/\$\{projectId\}\/documents`/);
    assert.match(source("src/app/api/projects/pert-cpm/route.ts"), /proxyToBackend\("\/api\/v1\/projects\/pert-cpm"/);
  });

  it("is gone from the contractor homepage", () => {
    assert.equal(exists("src/components/PertCpmUpload.tsx"), false);
    for (const page of ["contractor", "site-engineer", "manager", "pending", "admin"]) {
      assert.doesNotMatch(source(`src/app/dashboard/${page}/page.tsx`), /PertCpmUpload|Upload PERT-CPM/, page);
    }
  });

  it("asks only for basic project details, never PERT-CPM contents", () => {
    const form = source("src/components/ProjectAssignment.tsx");
    assert.doesNotMatch(form, /field\("(activit|critical|duration|cost|schedule)/i);
  });

  it("leaves the official PERT-CPM form untouched", () => {
    assert.doesNotMatch(source("src/components/forms/PertDocument.tsx"), /upload/i);
  });
});
