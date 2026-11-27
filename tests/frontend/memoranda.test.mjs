import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  bodyProblem,
  canEditMemoranda,
  canViewMemoranda,
  catchUpNeeded,
  dailyPayload,
  MEMO_TYPES,
  memorandaUrl,
  memorandumDates,
  memorandumSummary,
  memoTitle,
  notesProblem,
  notesRule,
  parseMemoranda,
  parseMemorandum,
  POLL_INTERVAL_MS,
  readLabel,
  splitMemoranda,
} from "../../src/lib/memoranda.ts";
import { isMemorandum, LETTER_CATEGORY_LABELS, letterParts } from "../../src/lib/dashboard-feeds.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const exists = (path) => existsSync(new URL(`../../${path}`, import.meta.url));
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const DOCUMENT_ID = "22222222-2222-4222-8222-222222222222";
const LETTER = [
  "MEMORANDUM",
  "",
  "Project:  Completion Of Gent's Dormitory Phase II (25PlU02)",
  "Location: Butuan City",
  "To:       Daniel Olofernes (olofernesdaniel), Contractor",
  "From:     Erica Del Carmen (erica.delcarmen), Project Manager",
  "Date:     30 October 2026",
  "Subject:  Daily Manpower Report for 31 March 2026",
  "-".repeat(72),
  "",
  "1. MANPOWER ON SITE ON 31 MARCH 2026",
  "   Role       Number",
  "   Mason           7",
].join("\n");

const DRAFT = {
  id: DOCUMENT_ID, project_id: PROJECT_ID, kind: "daily_memorandum", title: "Daily Manpower Report", memo_type: "manpower", notes: null,
  status: "draft", error: null, memo_date: "2026-03-31", as_of: "2026-03-31", recipient_id: "33333333-3333-4333-8333-333333333333",
  recipient_username: "olofernesdaniel", recipient_name: "Daniel Olofernes", subject: "Daily Manpower Report for 31 March 2026",
  header: LETTER.split("\n\n1.")[0], body: "1. MANPOWER ON SITE ON 31 MARCH 2026", letter: LETTER, model: "gemini",
  created_by: "erica.delcarmen", created_at: "2026-10-29T01:00:00Z", updated_by: "erica.delcarmen", updated_at: "2026-10-29T01:00:00Z",
  generated_at: "2026-10-29T01:01:00Z", sent_by: null, sent_at: null, letter_id: null, read_at: null, can_edit: true,
};

describe("Memoranda (the nine Daily Memo types and their notes)", () => {
  it("offers the nine types in order, with the Catch-up Plan apart", () => {
    assert.deepEqual(MEMO_TYPES.map((type) => type.label), [
      "Daily Site Report / Daily Accomplishment Report", "Daily Manpower Report", "Daily Equipment Report",
      "Daily Materials Report / Delivery Memo", "Daily Safety Report / Toolbox Meeting Memo", "Daily Weather Report",
      "Site Instruction Memo", "Daily Quality / Inspection Memo", "Incident / Non-Conformance Memo",
    ]);
    assert.equal(memoTitle("catch_up_plan", null), "Catch-up Plan Memorandum");
    assert.equal(memoTitle("daily_memorandum", "weather"), "Daily Weather Report");
  });

  it("requires notes for materials and quality, offers them for safety and incident, and takes none otherwise", () => {
    assert.deepEqual(MEMO_TYPES.filter((type) => type.notes === "required").map((type) => type.value), ["materials", "quality"]);
    assert.deepEqual(MEMO_TYPES.filter((type) => type.notes === "optional").map((type) => type.value), ["safety", "incident"]);
    assert.equal(notesRule("manpower"), "none");
    assert.equal(notesProblem("materials", "  "), "Write the notes for this memo first.");
    assert.equal(notesProblem("quality", "Slump test passed."), null);
    assert.equal(notesProblem("safety", ""), null);
    assert.equal(notesProblem("incident", "x".repeat(2001)), "The notes can be at most 2,000 characters.");
    assert.equal(notesProblem("weather", "x".repeat(5000)), null); // not sent for this type
  });

  it("sends the notes only for the types that take them", () => {
    assert.deepEqual(dailyPayload("materials", "2026-03-31", "  50 bags of cement. ", ""), {
      kind: "daily_memorandum", memo_type: "materials", memo_date: "2026-03-31", notes: "50 bags of cement.", recipient_id: null,
    });
    assert.equal(dailyPayload("manpower", "2026-03-31", "typed before switching type", "x").notes, null);
    assert.equal(dailyPayload("safety", "2026-03-31", "   ", "x").notes, null);
  });
});

describe("Memoranda (backend answers: the letter only)", () => {
  it("reads a document without facts or fact IDs", () => {
    const item = parseMemorandum({ ...DRAFT, facts: [{ id: "P0" }] });
    assert.equal(item.status, "draft");
    assert.equal(item.memo_type, "manpower");
    assert.equal("facts" in item, false);
    assert.equal(item.letter, LETTER);
    assert.equal(memorandumSummary(item), "Draft · Daily Manpower Report for 31 March 2026 · to Daniel Olofernes (olofernesdaniel)");
  });

  it("refuses an unexpected answer", () => {
    assert.equal(parseMemorandum(null), null);
    assert.equal(parseMemorandum({ ...DRAFT, kind: "recommendations" }), null);
    assert.equal(parseMemorandum({ ...DRAFT, status: "approved" }), null);
    assert.equal(parseMemorandum({ ...DRAFT, memo_type: "gossip" }).memo_type, null);
    assert.deepEqual(parseMemoranda([DRAFT, { id: 1 }]).map((item) => item.id), [DOCUMENT_ID]);
    assert.equal(parseMemoranda({}), null);
  });

  it("summarizes a generating, not created or unaddressed letter", () => {
    const generating = parseMemorandum({ ...DRAFT, status: "generating", subject: null, recipient_id: null, recipient_username: null, recipient_name: null });
    assert.equal(memorandumSummary(generating), "Generating… · Daily Manpower Report · no recipient chosen");
    const failed = parseMemorandum({ ...DRAFT, status: "failed", error: "The letter could not be created. Try again." });
    assert.equal(memorandumSummary(failed).split(" · ")[0], "Not created");
  });

  it("lists the drafts apart from the sent letters, newest sent first, read or unread", () => {
    const sent = { ...DRAFT, id: "44444444-4444-4444-8444-444444444444", status: "sent", can_edit: false, sent_at: "2026-10-29T17:30:00Z" };
    const older = { ...sent, id: "66666666-6666-4666-8666-666666666666", sent_at: "2026-10-20T01:00:00Z", read_at: "2026-10-21T01:00:00Z" };
    const split = splitMemoranda(parseMemoranda([older, DRAFT, sent]));
    assert.deepEqual(split.working.map((item) => item.id), [DOCUMENT_ID]);
    assert.deepEqual(split.sent.map((item) => item.id), [sent.id, older.id]);
    assert.deepEqual(split.sent.map(readLabel), ["Unread", "Read"]);
  });
});

describe("Memoranda (who, when, where)", () => {
  it("is the manager's only: site engineers, contractors and admins see no Memoranda section", () => {
    assert.equal(canEditMemoranda("manager"), true);
    assert.equal(canViewMemoranda("manager"), true);
    for (const role of ["site_engineer", "contractor", "admin", "pending"]) {
      assert.equal(canViewMemoranda(role), false, role);
      assert.equal(canEditMemoranda(role), false, role);
    }
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(source("src/lib/project-sections.ts"), /memoranda: canViewMemoranda\(role\)/);
    assert.match(page, /\{section === "memoranda" && <MemorandaSection /);
    assert.match(page, /loadProjectMemoranda\(projectId\)/);
  });

  it("builds the proxy URLs", () => {
    assert.equal(memorandaUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/memoranda`);
    assert.equal(memorandaUrl(PROJECT_ID, DOCUMENT_ID), `/api/projects/${PROJECT_ID}/memoranda/${DOCUMENT_ID}`);
    assert.equal(memorandaUrl(PROJECT_ID, DOCUMENT_ID, "send"), `/api/projects/${PROJECT_ID}/memoranda/${DOCUMENT_ID}/send`);
    assert.equal(memorandaUrl(PROJECT_ID, DOCUMENT_ID, "regenerate"), `/api/projects/${PROJECT_ID}/memoranda/${DOCUMENT_ID}/regenerate`);
  });

  it("offers only verified logbook dates, newest first", () => {
    const logbooks = [
      { log_date: "2026-03-28", status: "verified" }, { log_date: "2026-03-31", status: "verified" },
      { log_date: "2026-04-01", status: "needs_review" }, { log_date: "2026-03-30", status: "verified" },
    ];
    assert.deepEqual(memorandumDates(logbooks), ["2026-03-31", "2026-03-30", "2026-03-28"]);
  });

  it("offers a Catch-up Plan only when recorded work shows an activity behind", () => {
    const base = { available: true, thresholds: { behind: -5 } };
    const behind = { late_critical: false, delay_days: 0, slippage: -60, work_days: 3 };
    const onTrack = { late_critical: false, delay_days: 0, slippage: 0, work_days: 3 };
    assert.equal(catchUpNeeded({ ...base, activities: [onTrack, behind] }), true);
    assert.equal(catchUpNeeded({ ...base, activities: [onTrack] }), false);
    assert.equal(catchUpNeeded({ ...base, activities: [{ ...behind, work_days: 0 }] }), false); // no work recorded yet
    assert.equal(catchUpNeeded({ ...base, activities: [{ ...onTrack, late_critical: true }] }), true);
    assert.equal(catchUpNeeded({ ...base, available: false, activities: [behind] }), false);
    assert.equal(catchUpNeeded({ error: "x" }), false);
  });

  it("checks the edited text", () => {
    assert.equal(bodyProblem("  "), "The letter text cannot be empty.");
    assert.equal(bodyProblem("x".repeat(18001)), "The letter text can be at most 18,000 characters.");
    assert.equal(bodyProblem("1. MANPOWER ON SITE"), null);
    assert.equal(POLL_INTERVAL_MS, 3000);
  });
});

describe("Memoranda (the manager's screen)", () => {
  const component = source("src/components/ProjectMemoranda.tsx");

  it("has the two choices: a Daily Memo (type, date, notes when needed) and the Catch-up Plan", () => {
    assert.match(component, /<h3>Daily Memo<\/h3>/);
    assert.match(component, /MEMO_TYPES\.map\(\(type\) => <option key=\{type\.value\} value=\{type\.value\}>\{type\.label\}<\/option>\)/);
    assert.match(component, /\{rule !== "none" && \(/);
    assert.match(component, /rule === "required" \? "Notes \(required\)" : "Notes \(optional\)"/);
    assert.match(component, /disabled=\{busy \|\| !memoDate \|\| \(rule === "required" && !notes\.trim\(\)\)\}/);
    assert.match(component, /<h3>\{CATCH_UP_TITLE\}<\/h3>/);
  });

  it("shows Generating…, then the letter as the preview, with Edit, Send and Delete; Try again only when not created", () => {
    assert.match(component, /Generating… This can take up to two minutes\./);
    assert.match(component, /<pre className="pd-memo-text">\{item\.letter \?\? item\.body\}<\/pre>/);
    assert.match(component, />Edit<\/button>/);
    assert.match(component, />Send<\/button>/);
    assert.match(component, /onClick=\{\(\) => void discard\(\)\} disabled=\{busy\}>Delete<\/button>/);
    assert.doesNotMatch(component, />Discard<\/button>/);
    assert.match(component, /\{item\.status === "failed" && <button type="button" className="pd-small-button" onClick=\{\(\) => void tryAgain\(\)\}/);
    assert.match(component, /confirmDialog\("Delete this letter\? This cannot be undone\."/);
    assert.match(component, /It cannot be edited after sending\./);
    assert.match(component, /setTimeout\(\(\) => void load\(\), POLL_INTERVAL_MS\)/);
  });

  it("never shows fact IDs, the facts or the check", () => {
    assert.doesNotMatch(component, /Based on|facts|cited|sourceLabel/);
  });

  it("keeps the sent letters as history: date, type, recipient, read or unread", () => {
    assert.match(component, /Sent letters \(\{sent\.length\}\)/);
    assert.match(component, /<th>Sent<\/th><th>Type<\/th><th>To<\/th><th>Status<\/th>/);
    assert.match(component, /formatProjectDate\(manilaDate\(item\.sent_at\)\)/);
    assert.match(component, /<td>\{readLabel\(item\)\}<\/td>/);
  });

  it("lets only the manager delete a sent letter, after confirming", () => {
    assert.match(component, /<SentHistory items=\{sent\} projectId=\{projectId\} canEdit=\{canEdit\} onRemove=\{remove\} \/>/);
    assert.match(component, /\{canEdit && \(\s*<>\s*\{" "\}\s*<button type="button" className="pd-small-button" onClick=\{\(\) => void remove\(item\)\} disabled=\{busy\}>Delete<\/button>/);
    assert.match(component, /confirmDialog\("Delete this sent letter and the contractor's copy\? This cannot be undone\."/);
    assert.match(component, /requestJson<unknown>\(memorandaUrl\(projectId, item\.id\), \{ method: "DELETE" \}/);
  });
});

describe("Memoranda (the contractor's reading view)", () => {
  it("labels the memorandum letters and still the manual letters sent before them", () => {
    assert.equal(LETTER_CATEGORY_LABELS.daily_memorandum, "Daily Memorandum");
    assert.equal(LETTER_CATEGORY_LABELS.catch_up_plan, "Catch-up Plan Memorandum");
    assert.equal(LETTER_CATEGORY_LABELS.plan_change, "Construction plan change");
    assert.equal(isMemorandum("catch_up_plan"), true);
    assert.equal(isMemorandum("other"), false);
  });

  it("splits a letter into the header's fields and its text", () => {
    const parts = letterParts(LETTER);
    assert.equal(parts.title, "MEMORANDUM");
    assert.deepEqual(parts.fields.map((field) => field.label), ["Project", "Location", "To", "From", "Date", "Subject"]);
    assert.equal(parts.fields[5].value, "Daily Manpower Report for 31 March 2026");
    assert.equal(parts.text, "1. MANPOWER ON SITE ON 31 MARCH 2026\n   Role       Number\n   Mason           7");
    assert.deepEqual(letterParts("A plain letter."), { title: "", fields: [], text: "A plain letter." });
    const formal = "Republic of the Philippines\n\n1 November 2026\n\nContractor\n\nSubject: x\n\nDear Sir/Madam:\n\nText.\n\nRespectfully yours,";
    assert.deepEqual(letterParts(formal), { title: "", fields: [], text: formal }); // a formal letter is shown whole
  });

  it("opens a memorandum in a dialog and marks it read", () => {
    const notifications = source("src/components/ContractorNotifications.tsx");
    assert.match(notifications, /item\.letter && isMemorandum\(item\.letter\.category\) \? \(/);
    assert.match(notifications, /<MemorandumLetter item=\{item\} letter=\{item\.letter\} onOpen=\{\(\) => void markRead\(item\)\} \/>/);
    assert.match(notifications, /dialog\.current\?\.showModal\(\);\s*onOpen\(\);/);
    assert.match(notifications, /<dialog ref=\{dialog\} className="md-reader md-reader--document"/);
    assert.match(notifications, /<pre className="md-reader-text">\{parts\.text\}<\/pre>/);
    assert.match(source("src/styles/dashboards/main-dashboard.css"), /\.md-reader \{[^}]*max-width: min\(820px, calc\(100vw - 32px\)\)/);
  });
});

describe("Memoranda replace the manual letters", () => {
  it("removed the letter form, its helpers and its proxy", () => {
    assert.equal(exists("src/components/ProjectLetters.tsx"), false);
    assert.equal(exists("src/app/api/projects/[projectId]/letters/route.ts"), false);
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.doesNotMatch(page, /ProjectLetters|loadProjectLetters|canSendLetters|Letters to the contractor/);
    assert.doesNotMatch(source("src/lib/feeds.ts"), /loadProjectLetters/);
    const feeds = source("src/lib/dashboard-feeds.ts");
    for (const name of ["LETTER_CATEGORIES", "validateLetter", "EMPTY_LETTER", "projectLettersUrl", "canSendLetters"]) {
      assert.doesNotMatch(feeds, new RegExp(`export (const|function) ${name}\\b`), name);
    }
  });
});

describe("Memoranda replace the recommendations", () => {
  it("removed the recommendations UI, helper and proxy", () => {
    assert.equal(exists("src/components/ProjectRecommendations.tsx"), false);
    assert.equal(exists("src/lib/recommendations.ts"), false);
    assert.equal(exists("src/app/api/projects/[projectId]/recommendations/route.ts"), false);
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.doesNotMatch(page, /Recommendation/);
    assert.match(page, /<ProjectMemoranda/);
  });

  it("proxies every memoranda endpoint with checked ids", () => {
    const list = source("src/app/api/projects/[projectId]/memoranda/route.ts");
    assert.match(list, /export async function GET/);
    assert.match(list, /export async function POST/);
    const one = source("src/app/api/projects/[projectId]/memoranda/[documentId]/route.ts");
    for (const method of ["GET", "PATCH", "DELETE"]) assert.match(one, new RegExp(`export async function ${method}`));
    assert.match(one, /isUuid\(documentId\)/);
    assert.match(source("src/app/api/projects/[projectId]/memoranda/[documentId]/send/route.ts"), /memoranda\/\$\{documentId\}\/send/);
    assert.match(source("src/app/api/projects/[projectId]/memoranda/[documentId]/regenerate/route.ts"), /memoranda\/\$\{documentId\}\/regenerate/);
  });
});
