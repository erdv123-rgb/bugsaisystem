import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  buildLogbookUpload,
  canEditLogbooks,
  checkLogbookUpload,
  confirmed,
  countProblem,
  logbookFileUrl,
  logbookFormProject,
  logbookPagePath,
  logbooksPagePath,
  logbooksUrl,
  logbookUrl,
  logbookVerifyUrl,
  normalizeLogbookData,
  parseLogbookDetail,
  parseLogbookList,
  slotLabel,
  typed,
  valuesNeedingReview,
  WEATHER_SLOTS,
  WEATHER_UNREAD_LABEL,
} from "../../src/lib/daily-logbooks.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const LOGBOOK_ID = "22222222-2222-4222-8222-222222222222";
const read = (value, confidence = 0.95) => ({ value, confidence });

const DATA = {
  clNo: read("0045"),
  date: read("April 15, 2026"),
  weather: { "am-7": "fair", "pm-1": "rainy_shower" },
  weatherConfidence: { "am-7": 0.9, "pm-1": 0.6, "pm-5": 0.1 },
  manpower: { Laborer: read("18"), Mason: read("4", 0.55) },
  manpowerOthers: [{ name: read(""), count: read("3") }],
  equipment: { "Dump Truck": { status: read("operational"), units: read("2") } },
  equipmentOthers: [],
  activities: { "Civil/ Structural Works": [read("Pouring of footing F-1 to F-4"), read("Rebar", 0.4)] },
  visitors: [{ name: read("Visitor One"), position: read(""), company: read("ECO"), gender: read("", 0) }],
  concerns: { "Issues/ Risk:": read("Afternoon rain.", 0.7) },
};
const SUMMARY = {
  id: LOGBOOK_ID, project_id: PROJECT_ID, log_date: "2026-04-15", cl_no: "0045", status: "needs_review", values_to_review: 4,
  uploaded_by: "juan", uploaded_at: "2026-04-15T08:00:00Z", verified_by: null, verified_at: null,
  file: { file_id: "f", filename: "logbook.png", content_type: "image/png", size_bytes: 10 },
};

describe("logbook upload (checked again by the backend)", () => {
  const scan = { name: "logbook.jpg", size: 2048 };

  it("asks for a real, non-future date and a PDF, JPG or PNG scan", () => {
    assert.equal(checkLogbookUpload("2026-04-15", scan, "2026-10-15"), null);
    assert.equal(checkLogbookUpload("", scan, "2026-10-15"), "Enter the date of the logbook sheet.");
    assert.equal(checkLogbookUpload("2026-02-30", scan, "2026-10-15"), "Enter a valid date.");
    assert.equal(checkLogbookUpload("2026-10-16", scan, "2026-10-15"), "The logbook date cannot be in the future.");
    assert.equal(checkLogbookUpload("2026-04-15", null, "2026-10-15"), "Choose the scanned logbook sheet.");
    for (const name of ["logbook.docx", "logbook", "logbook.png.exe"]) {
      assert.equal(checkLogbookUpload("2026-04-15", { name, size: 10 }, "2026-10-15"), "Upload the scan as a PDF, JPG or PNG file.", name);
    }
    assert.equal(checkLogbookUpload("2026-04-15", { name: "scan.PDF", size: 0 }, "2026-10-15"), "The chosen file is empty.");
  });

  it("sends the original scan with its date, and replaces a draft only when asked", () => {
    const body = buildLogbookUpload("2026-04-15", new Blob(["x"]), "scan.png", false);
    assert.equal(body.get("log_date"), "2026-04-15");
    assert.equal(body.get("replace_draft"), null);
    assert.equal(body.get("file").name, "scan.png");
    assert.equal(buildLogbookUpload("2026-04-15", new Blob(["x"]), "scan.png", true).get("replace_draft"), "true");
  });

  it("offers upload and review to site engineers only", () => {
    assert.equal(canEditLogbooks("site_engineer"), true);
    for (const role of ["admin", "manager", "contractor", "pending"]) assert.equal(canEditLogbooks(role), false, role);
  });
});

describe("review", () => {
  it("lists the values below the threshold, like the backend's verify check", () => {
    assert.deepEqual(valuesNeedingReview(DATA, 0.8), [
      "Weather pm-1", "Manpower Mason", "Civil/ Structural Works, line 2", "Issues/ Risk",
    ]);
    // A slot confidence without a colour (pm-5) and an empty optional visitor field are not counted.
    const blankHeader = { ...DATA, clNo: read("", 0), date: read("", 0) };
    assert.deepEqual(valuesNeedingReview(blankHeader, 0.8).slice(0, 2), ["CL No.", "Date"]);
  });

  it("trusts values typed or confirmed by the site engineer", () => {
    assert.deepEqual(typed("5"), { value: "5", confidence: 1 });
    assert.deepEqual(confirmed(read("4", 0.55)), { value: "4", confidence: 1 });
    const reviewed = { ...DATA, manpower: { ...DATA.manpower, Mason: typed("5") } };
    assert.equal(valuesNeedingReview(reviewed, 0.8).includes("Manpower Mason"), false);
  });

  it("accepts whole numbers only in the count columns", () => {
    for (const ok of ["", "0", "18", " 7 "]) assert.equal(countProblem(ok), null, ok);
    for (const bad of ["five", "1.5", "-2", "18 pax", "12345"]) assert.equal(countProblem(bad), "Enter a whole number or leave it empty.", bad);
  });

  it("names the 24 hour slots of the weather clock", () => {
    assert.equal(WEATHER_SLOTS.length, 24);
    assert.deepEqual([WEATHER_SLOTS[0], WEATHER_SLOTS[11], WEATHER_SLOTS[12], WEATHER_SLOTS[23]], ["am-0", "am-11", "pm-0", "pm-11"]);
    assert.equal(slotLabel("am-7"), "7-8 AM");
    assert.equal(slotLabel("pm-0"), "12-1 PM");
    assert.equal(slotLabel("am-11"), "11-12 AM");
  });
});

describe("reading the backend's answers", () => {
  it("keeps only well-formed values and fills missing parts with empty ones", () => {
    const data = normalizeLogbookData({ clNo: read("1"), manpower: { Laborer: read("3"), Mason: "4" }, weather: { "am-1": "fair", "am-2": 3 }, visitors: [{ name: read("x") }] });
    assert.deepEqual(data, {
      clNo: read("1"), date: { value: "", confidence: 0 }, weather: { "am-1": "fair" }, weatherConfidence: {},
      manpower: { Laborer: read("3") }, manpowerOthers: [], equipment: {}, equipmentOthers: [], activities: {}, visitors: [], concerns: {},
    });
    assert.equal(normalizeLogbookData(null), null);
    assert.equal(normalizeLogbookData([]), null);
  });

  it("parses the list and the detail, and rejects unexpected answers", () => {
    assert.deepEqual(parseLogbookList([SUMMARY, { id: 5 }, { ...SUMMARY, status: "approved" }]), [SUMMARY]);
    assert.equal(parseLogbookList({}), null);
    const detail = parseLogbookDetail({ ...SUMMARY, data: DATA, extracted: DATA, ocr_text: "CL No: 0045", extraction_issues: ["x", 3], extraction_model: "gemini", reviewed_by: null, updated_at: "2026-04-15T08:00:00Z", review_threshold: 0.8 });
    assert.equal(detail.data.clNo.value, "0045");
    assert.deepEqual(detail.extraction_issues, ["x"]);
    assert.equal(detail.review_threshold, 0.8);
    assert.equal(parseLogbookDetail({ ...SUMMARY, data: "x", extracted: DATA }), null);
    assert.equal(parseLogbookDetail(null), null);
  });

  it("prints the project's code and title on the form", () => {
    const project = logbookFormProject({ project_code: "PRJ-1", name: "Gents Dormitory", location: "Butuan", start_date: "2026-01-05", end_date: "2026-12-20", status: "ongoing" });
    assert.equal(project.projectId, "PRJ-1");
    assert.equal(project.title, "Gents Dormitory");
  });
});

describe("pages and server routes", () => {
  it("uses this app's server routes for every call", () => {
    assert.equal(logbooksUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/logbooks`);
    assert.equal(logbookUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}`);
    assert.equal(logbookFileUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/file`);
    assert.equal(logbookVerifyUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/verify`);
    assert.equal(logbooksPagePath(PROJECT_ID), `/dashboard/projects/${PROJECT_ID}/logbooks`);
    assert.equal(logbookPagePath(PROJECT_ID, LOGBOOK_ID), `/dashboard/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}`);
  });

  it("proxies to the backend with ID checks and the upload timeout", () => {
    const list = source("src/app/api/projects/[projectId]/logbooks/route.ts");
    assert.match(list, /if \(!isUuid\(projectId\)\) return notFound\(\);/);
    assert.match(list, /proxyToBackend\(\s*`\/api\/v1\/projects\/\$\{projectId\}\/logbooks`,\s*\{ method: "POST", body: await request\.formData\(\) \},\s*\{ timeoutMs: TIMEOUTS\.upload/);
    const one = source("src/app/api/projects/[projectId]/logbooks/[logbookId]/route.ts");
    assert.match(one, /if \(!isUuid\(projectId\) \|\| !isUuid\(logbookId\)\) return notFound\(\);/);
    for (const method of ["GET", "PUT", "DELETE"]) assert.match(one, new RegExp(`export async function ${method}\\(`));
    assert.match(source("src/app/api/projects/[projectId]/logbooks/[logbookId]/file/route.ts"), /proxyFileFromBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/logbooks\/\$\{logbookId\}\/file`\)/);
    assert.match(source("src/app/api/projects/[projectId]/logbooks/[logbookId]/verify/route.ts"), /\/logbooks\/\$\{logbookId\}\/verify`, \{\s*method: "POST"/);
  });

  it("keeps pending and signed-out users out and offers editing to site engineers only", () => {
    for (const path of ["src/app/dashboard/projects/[projectId]/logbooks/page.tsx", "src/app/dashboard/projects/[projectId]/logbooks/[logbookId]/page.tsx"]) {
      const page = source(path);
      assert.match(page, /if \(!user\) redirect\("\/"\)/);
      assert.match(page, /if \(user\.role === "pending"\) redirect\("\/dashboard\/pending"\)/);
      assert.match(page, /canEditLogbooks\(user\.role\)/);
    }
    const list = source("src/components/ProjectLogbooks.tsx");
    assert.match(list, /\{canUpload && \(/);
    const review = source("src/components/LogbookReview.tsx");
    assert.match(review, /const editable = canEdit && status === "needs_review";/);
    assert.match(review, /<fieldset disabled=\{!editable \|\| busy !== ""\}/);
  });

  it("shows the scan beside the fields, the official form, and blocks Verify until reviewed", () => {
    const review = source("src/components/LogbookReview.tsx");
    assert.match(review, /<iframe className="lb-scan-frame" src=\{scanUrl\}/);
    assert.match(review, /<img className="lb-scan-image" src=\{scanUrl\}/);
    assert.match(review, /<LogbookDocument extracted=\{\{ project, data \}\} \/>/);
    assert.match(review, /disabled=\{busy !== "" \|\| pending\.length > 0\}/);
    assert.match(review, /Confirm as read/);
  });

  it("links the project page to the logbooks without inventing site logs", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /loadProjectLogbooks\(project\.id\)/);
    assert.match(page, /<Link href=\{logbooksPagePath\(project\.id\)\}>/);
    assert.match(page, /No site logs yet\./);
  });

  it("places 'Others' equipment on the official form's free rows", () => {
    const form = source("src/components/forms/LogbookDocument.tsx");
    assert.match(form, /\(data\.equipmentOthers \?\? \[\]\)\.slice\(0, EQUIPMENT_ROWS\.length - 1 - EQUIPMENT_RIGHT\.length\)/);
  });
});

describe("weather clock that could not be read", () => {
  it("blocks Verify until the site engineer deals with the weather, like the backend", () => {
    assert.equal(WEATHER_UNREAD_LABEL, "Weather (the clock could not be read automatically)");
    const unread = { ...DATA, weatherUnread: true };
    assert.ok(valuesNeedingReview(unread, 0.8).includes(WEATHER_UNREAD_LABEL));
    assert.ok(!valuesNeedingReview(DATA, 0.8).includes(WEATHER_UNREAD_LABEL));
    const backend = readFileSync(new URL("../../rag_backend/services/logbook_extraction.py", import.meta.url), "utf8");
    assert.match(backend, /WEATHER_UNREAD_LABEL = "Weather \(the clock could not be read automatically\)"/);
  });

  it("keeps the flag only when the backend sets it to true", () => {
    assert.equal(normalizeLogbookData({ ...DATA, weatherUnread: true }).weatherUnread, true);
    assert.equal("weatherUnread" in normalizeLogbookData({ ...DATA, weatherUnread: "yes" }), false);
    assert.equal("weatherUnread" in normalizeLogbookData(DATA), false);
  });

  it("clears the flag when the weather is entered or explicitly checked", () => {
    const review = source("src/components/LogbookReview.tsx");
    assert.match(review, /delete draft\.weatherUnread; \/\/ the site engineer is entering the weather from the scan/);
    assert.match(review, /Weather checked against the scan/);
  });
});
