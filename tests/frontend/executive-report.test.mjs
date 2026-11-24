import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { buildDocx, buildPdf, crc32, pdfPages, winAnsi, wrapText, xmlEscape } from "../../src/lib/doc-export.ts";
import {
  bodyBlocks,
  executiveReportDocument,
  executiveReportFileName,
  executiveReportUrl,
  executiveSummary,
  fileName,
  headerBlocks,
  letterDocument,
  parseExecutiveReport,
} from "../../src/lib/executive-report.ts";

const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const HEADER = [
  "                     Republic of the Philippines\n                       Caraga State University\n                 Engineering and Construction Office\n                      Ampayon, Butuan City 8600",
  "24 November 2026",
  "Juan Dela Cruz\nContractor\nSchool Building\nProject code: PRJ-001",
  "Subject: Executive Report as of 24 November 2026",
  "Dear Mr./Ms. Dela Cruz:",
].join("\n\n");
const CLOSING = "Respectfully yours,\n\n\nEngineering and Construction Office\neco@example.edu";

const REPORT = {
  as_of: "2026-11-24", period_start: "2026-11-01",
  project: { project_id: "PRJ-001", title: "School Building", location: "Butuan City", project_cost: 1000, contractor: "ABC Builders", start_date: "2026-01-05", completion_date: "2026-12-20", status: "ongoing" },
  contract: {
    original_contract_amount: 1000, revised_contract_amount: 1000, change_order: false, effectivity_date: "2026-01-05", suspension_days: 0, extension_days: 0,
    original_contract_days: 350, revised_contract_days: 350, original_expiry_date: "2026-12-20", revised_expiry_date: "2026-12-20",
    contract_time_elapsed: 324, calendar_days_elapsed: 324, percent_time_elapsed: 92.57,
  },
  progress: { planned_percent: 80, actual_percent: 62.5, actual_source: "swa", slippage: -17.5, status: "critical", remarks: "Critically behind schedule", this_period_percent: 5, previous_percent: 57.5 },
  financial: { total_contract_cost: 1000, cost_previous: 575, cost_this_period: 50, cost_to_date: 625, cost_balance: 375, cost_percent: 62.5 },
  work_groups: [
    { label: "Earthworks", amount: 600, weight: 60, percent_to_date: 45, cost_to_date: 450, cost_balance: 150, accomplished: 75 },
    { label: "Concrete", amount: 400, weight: 40, percent_to_date: 17.5, cost_to_date: 175, cost_balance: 225, accomplished: 43.75 },
  ],
  attention: [{ code: "B2", description: "Footings (concrete)", is_critical: true, planned_percent: 90, actual_percent: 40, slippage: -50, delay_days: 12, planned_finish: "2026-11-10", forecast_finish: "2026-12-30" }],
  recommendations: ["Issue the Catch-up Plan Memorandum."],
  subject: "Executive Report as of 24 November 2026", header: HEADER, closing: CLOSING,
};

const text = (bytes) => Buffer.from(bytes).toString("latin1");

describe("Executive Report data", () => {
  it("builds the URL with the date and the contractor only when valid", () => {
    assert.equal(executiveReportUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/executive-report`);
    assert.equal(executiveReportUrl(PROJECT_ID, "2026-11-24", "abc"), `/api/projects/${PROJECT_ID}/executive-report?as_of=2026-11-24&recipient_id=abc`);
    assert.equal(executiveReportUrl(PROJECT_ID, "24/11/2026"), `/api/projects/${PROJECT_ID}/executive-report`);
  });

  it("parses the report and refuses anything else", () => {
    assert.equal(parseExecutiveReport(null), null);
    assert.equal(parseExecutiveReport({ as_of: "2026-11-24" }), null);
    const parsed = parseExecutiveReport({ ...REPORT, work_groups: undefined, header: undefined });
    assert.deepEqual(parsed.work_groups, []);
    assert.equal(parsed.header, null);
  });

  it("states the actual from the SWA in the summary", () => {
    const summary = executiveSummary(REPORT);
    assert.match(summary, /Statement of Work Accomplished \(SWA\) is 62\.50%/);
    assert.match(summary, /planned 80\.00%/);
    assert.match(summary, /-17\.50%/);
    assert.match(summary, /critically behind schedule/);
  });

  it("starts with the memoranda's letter head and ends with the closing", () => {
    const document = executiveReportDocument(REPORT);
    const texts = document.blocks.map((block) => block.text ?? "");
    assert.equal(document.blocks[0].text, "Republic of the Philippines");
    assert.deepEqual(document.blocks[1], { type: "title", text: "Caraga State University" });
    assert.ok(texts.includes("SUBJECT: Executive Report as of 24 November 2026"));
    assert.ok(texts.includes("Dear Mr./Ms. Dela Cruz:"));
    assert.ok(texts.includes("EXECUTIVE REPORT"));
    assert.match(texts.at(-1), /^Respectfully yours,/);
    const physical = document.blocks.find((block) => block.type === "table");
    assert.deepEqual(physical.rows[0].slice(0, 3), ["80.00%", "62.50%", "-17.50%"]);
    assert.equal(executiveReportFileName(REPORT, "pdf"), "Executive Report - PRJ-001 - 2026-11-24.pdf");
  });
});

describe("Memoranda letters in the Executive Report's layout", () => {
  it("turns the letter head into centred lines, the subject and the salutation", () => {
    const blocks = headerBlocks(HEADER);
    assert.deepEqual(blocks.slice(0, 4).map((block) => block.type), ["subtitle", "title", "subtitle", "subtitle"]);
    assert.equal(blocks[4].text, "24 November 2026");
    assert.equal(blocks[6].bold, true);
  });

  it("finds the sections, lists and tables of the body", () => {
    const body = [
      "Please find below the Daily Manpower Report for 31 March 2026, prepared from the verified\nDaily Logbook of that date.",
      "Manpower:\n   Trade          Count\n   Mason          4\n   Carpenter      3",
      "Concerns:\n   1. Late delivery of cement.\n   2. Rain in the\n      afternoon.",
    ].join("\n\n");
    const blocks = bodyBlocks(body);
    assert.deepEqual(blocks.map((block) => block.type), ["paragraph", "heading", "preformatted", "heading", "bullets"]);
    assert.equal(blocks[0].text, "Please find below the Daily Manpower Report for 31 March 2026, prepared from the verified Daily Logbook of that date.");
    assert.equal(blocks[2].text, "Trade          Count\nMason          4\nCarpenter      3");
    assert.deepEqual(blocks[4].items, ["Late delivery of cement.", "Rain in the afternoon."]);
  });

  it("splits a sent letter into head, body and closing", () => {
    const item = {
      title: "Catch-up Plan Memorandum", subject: "Catch-up Plan Memorandum as of 24 November 2026", header: HEADER, status: "sent",
      memo_date: null, as_of: "2026-11-24", body: "Plan:\n   1. Add a second shift.",
      letter: `${HEADER}\n\nPlan:\n   1. Add a second shift.\n\n${CLOSING}`,
    };
    const document = letterDocument(item);
    const types = document.blocks.map((block) => block.type);
    assert.ok(types.includes("heading") && types.includes("bullets"));
    assert.equal(document.blocks.find((block) => block.type === "title" && block.text === "CATCH-UP PLAN MEMORANDUM").type, "title");
    assert.match(document.blocks.at(-1).text, /^Respectfully yours,/);
    assert.equal(document.title, item.subject);
  });
});

describe("DOCX and PDF files", () => {
  it("writes a ZIP with the Word parts", () => {
    assert.equal(crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
    const bytes = buildDocx(executiveReportDocument(REPORT));
    assert.equal(text(bytes.slice(0, 2)), "PK");
    const content = text(bytes);
    for (const part of ["[Content_Types].xml", "word/document.xml", "word/styles.xml", "word/_rels/document.xml.rels", "word/footer1.xml"]) assert.ok(content.includes(part), part);
    assert.ok(content.includes("Actual (SWA)"));
    assert.equal(xmlEscape('a<b & "c"\u0001'), "a&lt;b &amp; &quot;c&quot;");
  });

  it("writes a PDF with a valid cross-reference table", () => {
    const bytes = buildPdf(executiveReportDocument(REPORT));
    const content = text(bytes);
    assert.ok(content.startsWith("%PDF-1.4"));
    assert.ok(content.trimEnd().endsWith("%%EOF"));
    const startxref = Number(/startxref\n(\d+)/.exec(content)[1]);
    assert.equal(content.slice(startxref, startxref + 4), "xref");
    for (const [, offset, id] of content.slice(startxref).matchAll(/(\d{10}) 00000 n /g).map((match, index) => [match, match[1], index + 1])) {
      assert.equal(content.slice(Number(offset), Number(offset) + `${id} 0 obj`.length), `${id} 0 obj`);
    }
    assert.ok(content.includes("(Actual \\(SWA\\)) Tj"));
  });

  it("breaks pages and wraps text", () => {
    const pages = pdfPages([{ type: "preformatted", text: Array.from({ length: 200 }, (_, index) => `line ${index}`).join("\n") }]);
    assert.ok(pages.length >= 3);
    assert.ok(pages.at(-1).at(-1).includes(`(Page ${pages.length} of ${pages.length})`));
    for (const line of wrapText("word ".repeat(200), 100, 10)) assert.ok(line.length > 0 && line.length < 40);
    assert.equal(winAnsi("₱100 — “ok” 中"), "PHP 100 \u0097 \u0093ok\u0094 ?");
    assert.equal(fileName(['a/b:c', null, "  "], "docx"), "a b c.docx");
  });
});
