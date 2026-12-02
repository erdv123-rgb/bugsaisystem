import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  acceptSuggestion,
  buildLogbookUpload,
  canEditLogbooks,
  checkLogbookUpload,
  confirmed,
  countProblem,
  declineSuggestion,
  edited,
  hasSuggestion,
  logbookFileUrl,
  logbookFormProject,
  logbookPagePath,
  logbooksPagePath,
  logbooksUrl,
  logbookUrl,
  logbookVerifyUrl,
  normalizeLogbookData,
  openSuggestions,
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
  it("reviews only the CL No. and the Others (Specify) rows, like the backend's verify check", () => {
    // Low-confidence weather, manpower, activities and concerns are kept as read (no "Confirm as read").
    assert.deepEqual(valuesNeedingReview(DATA, 0.8), []);
    const unsure = {
      ...DATA,
      clNo: read("12", 0.4),
      date: read("", 0),
      manpowerOthers: [{ name: read("Welder", 0.5), count: read("2", 0.95) }],
      equipmentOthers: [{ name: read("Grinder", 0.95), status: read("operational", 0.3), units: read("1", 0.6) }],
    };
    assert.deepEqual(valuesNeedingReview(unsure, 0.8), [
      "CL No.", "Manpower others row 1 (role)", "Equipment others row 1 (status)", "Equipment others row 1 (units)",
    ]);
    // Nothing read from the weather clock still has to be entered.
    assert.deepEqual(valuesNeedingReview({ ...DATA, weatherUnread: true }, 0.8), [WEATHER_UNREAD_LABEL]);
    const review = source("src/components/LogbookReview.tsx");
    assert.match(review, /field\("CL No\.", data\.clNo, .*review: true \}\)/);
    assert.equal((review.match(/review: true/g) ?? []).length, 5); // CL No. + the four Others (Specify) fields
    assert.match(review, /<StatusSelect value=\{row\.status\} threshold=\{threshold\} review /);
  });

  it("trusts values typed or confirmed by the site engineer", () => {
    assert.deepEqual(typed("5"), { value: "5", confidence: 1 });
    assert.deepEqual(confirmed(read("4", 0.55)), { value: "4", confidence: 1 });
    const reviewed = { ...DATA, clNo: typed("12") };
    assert.equal(valuesNeedingReview(reviewed, 0.8).includes("CL No."), false);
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
    assert.equal(detail.ocr_text, "CL No: 0045"); // a logbook read before the scan went to the model directly
    assert.equal(parseLogbookDetail({ ...SUMMARY, data: DATA, extracted: DATA, ocr_text: null }).ocr_text, null);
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
    assert.match(review, /<ScanPreview\s+url=\{scanUrl\}/);
    assert.match(review, /<iframe className="lb-scan-frame" src=\{scan\.src\}/);
    assert.match(review, /<img className="lb-scan-image" src=\{scan\.src\}/);
    // A missing scan shows a plain message, not the server's JSON.
    assert.match(review, /response\.status === 404\s*\?\s*"The scan file is missing\./);
    assert.match(review, /<LogbookDocument extracted=\{\{ project, data \}\} \/>/);
    assert.match(review, /disabled=\{busy !== "" \|\| pending\.length > 0\}/);
    assert.match(review, /Confirm as read/);
  });

  it("links the project page to the logbooks without inventing site logs", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /loadProjectLogbooks\(projectId\)/);
    assert.match(page, /<Link className="pd-link-button" href=\{logbooksPagePath\(projectId\)\}>/);
    assert.match(page, /No site logs yet\./);
  });

  it("links to the upload from the site engineer dashboard and the blank form, never anywhere else", () => {
    const home = source("src/components/ProjectHome.tsx");
    assert.match(home, /\{logbookUpload && <Link href=\{logbooksPagePath\(project\.id\)\} className="project-card-action">Upload daily logbook<\/Link>\}/);
    assert.ok(home.indexOf("</Link>\n    </Link>") === -1); // the shortcut is not nested in the card link
    assert.match(source("src/app/dashboard/site-engineer/page.tsx"), /<ProjectHome access="projects"[^>]*logbookUpload \/>/);
    for (const role of ["manager", "contractor"]) assert.doesNotMatch(source(`src/app/dashboard/${role}/page.tsx`), /logbookUpload/, role);

    const preview = source("src/app/dashboard/forms/daily-logbook/page.tsx");
    assert.match(preview, /canEditLogbooks\(role\) \? \{ canUpload: true as const, projects: await loadMyProjects\(\) \} : \{ canUpload: false as const \}/);
    assert.ok(preview.indexOf("<LogbookUploadPanel") < preview.indexOf("<LogbookDocument />"));
    const panel = source("src/components/forms/LogbookUploadPanel.tsx");
    assert.match(panel, /<Link href=\{logbooksPagePath\(project\.id\)\}>\{project\.name\}<\/Link>/);
    assert.match(panel, /You have not been assigned to a project yet\./);
    assert.match(panel, /className="panel doc-upload no-print"/); // not printed with the form
    assert.doesNotMatch(panel, /type="file"|requestJson|logbooksUrl/); // only links: the upload stays on the project page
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

describe("suggested corrections (spelling and construction abbreviations)", () => {
  const line = { value: "Pourng of conc. ftg.", confidence: 0.9, suggestion: "Pouring of concrete footing" };

  it("offers a suggestion only when it differs from what was written", () => {
    assert.equal(hasSuggestion(line), true);
    assert.equal(hasSuggestion({ value: "a", confidence: 1, suggestion: "a" }), false);
    // Letter case and spacing alone are not a correction (older logbooks may still carry these).
    assert.equal(hasSuggestion({ value: "TILE  WORKS", confidence: 1, suggestion: "Tile Works" }), false);
    // Nor punctuation, "&" / "and" or singular / plural: only a changed word is a suggestion.
    assert.equal(hasSuggestion({ value: "SCAFFOLDINGS", confidence: 1, suggestion: "Scaffolding" }), false);
    assert.equal(hasSuggestion({ value: "tie - works", confidence: 1, suggestion: "Tie works" }), false);
    assert.equal(hasSuggestion({ value: "wire & wiring devices", confidence: 1, suggestion: "Wire and wiring devices" }), false);
    assert.equal(hasSuggestion({ value: "Piling CHB", confidence: 1, suggestion: "Piling Concrete Hollow Block" }), true);
    assert.equal(hasSuggestion({ value: "Pumbling Roughing Ins", confidence: 1, suggestion: "Plumbing Roughing Ins" }), true);
    // Only a number was read (no role written): nothing to correct, no guessed role.
    assert.equal(hasSuggestion({ value: "12", confidence: 1, suggestion: "Helper" }), false);
    assert.equal(hasSuggestion({ value: "a", confidence: 1, suggestion: "  " }), false);
    assert.equal(hasSuggestion(read("a")), false);
    assert.equal(hasSuggestion(undefined), false);
  });

  it("makes an accepted suggestion the confirmed value, and keeps the value as written when declined", () => {
    assert.deepEqual(acceptSuggestion(line), { value: "Pouring of concrete footing", confidence: 1 });
    assert.deepEqual(declineSuggestion(line), { value: "Pourng of conc. ftg.", confidence: 0.9 });
    assert.deepEqual(acceptSuggestion(read("x", 0.5)), { value: "x", confidence: 0.5 });
  });

  it("keeps an undecided suggestion while the value is edited or confirmed as read", () => {
    assert.deepEqual(edited(line, "Pouring of conc. ftg."), { value: "Pouring of conc. ftg.", confidence: 1, suggestion: "Pouring of concrete footing" });
    assert.deepEqual(edited(line, "Pouring of concrete footing"), { value: "Pouring of concrete footing", confidence: 1 }); // typed the suggestion
    assert.deepEqual(edited(read("4"), "5"), { value: "5", confidence: 1 });
    assert.deepEqual(confirmed(line), { value: "Pourng of conc. ftg.", confidence: 1, suggestion: "Pouring of concrete footing" });
  });

  it("does not count as a confirmation: confidence alone decides what needs review", () => {
    // A reviewed field (an "Others (Specify)" role) with a suggestion still needs review while its confidence is low.
    const low = { ...DATA, manpowerOthers: [{ name: { value: "Steelman", confidence: 0.5, suggestion: "Steel Man" }, count: read("2") }] };
    assert.ok(valuesNeedingReview(low, 0.8).includes("Manpower others row 1 (role)"));
  });

  it("lists the values with an open suggestion", () => {
    const data = {
      ...DATA,
      manpowerOthers: [{ name: { value: "Steelman", confidence: 1, suggestion: "Steel Man" }, count: read("2") }],
      equipmentOthers: [{ name: read("Grinder"), status: read("operational"), units: read("1") }],
      activities: { "Civil/ Structural Works": [read("Rebar"), line] },
      concerns: { "Issues/ Risk:": { value: "Lack of CHB", confidence: 1, suggestion: "Lack of Concrete Hollow Block" } },
    };
    assert.deepEqual(openSuggestions(data), ["Manpower others row 1 (role)", "Civil/ Structural Works, line 2", "Issues/ Risk"]);
    assert.deepEqual(openSuggestions(DATA), []);
  });

  it("keeps suggestions from the backend and drops malformed ones", () => {
    const data = normalizeLogbookData({ ...DATA, concerns: { "Issues/ Risk:": { value: "x", confidence: 1, suggestion: "y" }, "Comments:": { value: "x", confidence: 1, suggestion: 5 } } });
    assert.deepEqual(data.concerns, { "Issues/ Risk:": { value: "x", confidence: 1, suggestion: "y" } });
  });

  it("shows the suggestion with Use and Keep buttons on the review page", () => {
    const review = source("src/components/LogbookReview.tsx");
    assert.match(review, /onChange\(edited\(field, event\.target\.value\)\)/);
    assert.match(review, /onClick=\{\(\) => onChange\(acceptSuggestion\(field\)\)\}>Use suggestion</);
    assert.match(review, /onClick=\{\(\) => onChange\(declineSuggestion\(field\)\)\}>Keep as written</);
  });
});
