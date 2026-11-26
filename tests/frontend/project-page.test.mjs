import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import { isExcelFile, mapLinkUrl, pertCpmFileUrl, pertCpmPreviewKind, projectCoordinates } from "../../src/lib/project-detail.ts";

const root = fileURLToPath(new URL("../../", import.meta.url));
const source = (path) => readFileSync(join(root, path), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";

describe("project coordinates (never guessed)", () => {
  it("uses the project's stored latitude and longitude", () => {
    assert.deepEqual(projectCoordinates({ latitude: 17.6132, longitude: 121.727 }), { latitude: 17.6132, longitude: 121.727 });
  });

  it("returns null when coordinates are missing or invalid", () => {
    assert.equal(projectCoordinates({ latitude: null, longitude: null }), null);
    assert.equal(projectCoordinates({ latitude: 17.6, longitude: null }), null);
    assert.equal(projectCoordinates({ latitude: 95, longitude: 121 }), null);
  });

  it("links to the project on openstreetmap.org", () => {
    assert.equal(mapLinkUrl({ latitude: 17.6132, longitude: 121.727 }), "https://www.openstreetmap.org/?mlat=17.61320&mlon=121.72700#map=16/17.61320/121.72700");
  });

  it("never uses the browser's or the user's own location", () => {
    const files = [];
    const walk = (dir) => {
      for (const name of readdirSync(join(root, dir))) {
        const path = join(dir, name);
        if (statSync(join(root, path)).isDirectory()) walk(path);
        else if (/\.(ts|tsx)$/.test(name)) files.push(path);
      }
    };
    walk("src");
    for (const file of files) assert.doesNotMatch(source(file), /navigator\.geolocation|getCurrentPosition|watchPosition|\.locate\(/, file);
  });
});

describe("PERT-CPM viewer (the original file, never redrawn)", () => {
  it("shows PDFs and images in the page and offers other types as a download", () => {
    assert.equal(pertCpmPreviewKind("application/pdf"), "pdf");
    assert.equal(pertCpmPreviewKind("image/png"), "image");
    assert.equal(pertCpmPreviewKind("image/jpeg"), "image");
    assert.equal(pertCpmPreviewKind("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"), "download");
  });

  it("shows .xlsx workbooks in the page and leaves other spreadsheets as downloads", () => {
    assert.equal(isExcelFile("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "PERT-CPM.xlsx"), true);
    assert.equal(isExcelFile("application/octet-stream", "PERT-CPM.XLSX"), true);
    assert.equal(isExcelFile("application/octet-stream", "schedule.xls"), false);
    assert.equal(isExcelFile("text/csv", "schedule.csv"), false);
    assert.equal(isExcelFile("application/pdf", "schedule.xlsx"), false);
    const viewer = source("src/components/PertCpmViewer.tsx");
    assert.match(viewer, /<PertCpmExcel projectId=\{projectId\} \/>/);
    assert.match(source("src/components/PertCpmExcel.tsx"), /fetchFileFromBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/pert-cpm\/file`\)/);
  });

  it("loads the file from this app's server for the project", () => {
    assert.equal(pertCpmFileUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/pert-cpm`);
    const route = source("src/app/api/projects/[projectId]/pert-cpm/route.ts");
    assert.match(route, /if \(!isUuid\(projectId\)\)/);
    assert.match(route, /proxyFileFromBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/pert-cpm\/file`\)/);
  });

  it("embeds the original file and shows an honest empty state without a baseline", () => {
    const viewer = source("src/components/PertCpmViewer.tsx");
    assert.match(viewer, /\{kind === "pdf" && <PertCpmPdfViewer key=\{url\} url=\{url\} filename=\{baseline\.filename\} \/>\}/);
    assert.match(viewer, /<img className="pd-pert-image" src=\{url\}/);
    assert.match(viewer, /No PERT-CPM baseline yet\./);
    assert.doesNotMatch(viewer, /ocr|parse|extract|embed\(/i);
  });
});

describe("project page", () => {
  const page = source("src/app/dashboard/projects/[projectId]/page.tsx");

  it("keeps pending and signed-out users out and hides projects the backend refuses", () => {
    assert.match(page, /if \(!user\) redirect\("\/"\)/);
    assert.match(page, /if \(user\.role === "pending"\) redirect\("\/dashboard\/pending"\)/);
    assert.match(page, /if \(project === "not-found"\) notFound\(\)/);
    assert.match(source("src/lib/projects.ts"), /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}`\)/);
  });

  it("shows the project's own information and baseline status", () => {
    for (const label of ["Project", "Code", "Location", "Status", "Start", "End", "Baseline"]) assert.match(page, new RegExp(`<dt>${label}</dt>`));
    assert.match(page, /project\.pert_cpm \? "PERT-CPM uploaded" : "No PERT-CPM yet"/);
  });

  it("places weather and the map beside the PERT-CPM, from the project's location", () => {
    assert.match(page, /const coordinates = projectCoordinates\(project\);\s*const \[weather, sheet\] = await Promise\.all\(\[loadProjectWeather\(project\.id, coordinates !== null\), loadProgressSheet\(project\.id\)\]\);/);
    assert.match(page, /<aside id="weather" className="pd-side pd-anchor">\s*<ProjectWeather weather=\{weather\} location=\{project\.location\} \/>\s*<ProjectLocation projectId=\{project\.id\} name=\{project\.name\} location=\{project\.location\} coordinates=\{coordinates\} canEdit=\{canEditProjectLocation\(user\.role\)\} \/>/);
  });

  it("shows no invented progress or site logs: progress comes from the backend only", () => {
    // Stage 2: the page loads the backend's progress and passes it on; it computes and writes no
    // percentages itself (ProjectProgress shows "not available" until real data exists).
    assert.match(page, /loadProjectProgress\(project\.id, today\)/);
    assert.match(page, /<ProjectProgress progress=\{progress\} projectId=\{project\.id\}>/);
    assert.match(source("src/components/ProjectProgress.tsx"), /Progress is not available yet\./);
    assert.match(page, /No site logs yet\./);
    assert.doesNotMatch(page, /%<|S-curve|delay/i);
  });

  it("opens from the project cards on the homepage", () => {
    assert.match(source("src/components/ProjectHome.tsx"), /<Link href=\{`\/dashboard\/projects\/\$\{project\.id\}`\} className="project-card-link card-lift">/);
  });
});
