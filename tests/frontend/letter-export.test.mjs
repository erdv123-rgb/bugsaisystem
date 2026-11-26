import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { buildDocx, buildPdf, crc32, LETTERHEAD_SIZE, LETTERHEAD_URL, pdfPages, winAnsi, wrapText, xmlEscape } from "../../src/lib/doc-export.ts";
import { bodyBlocks, fileName, headerBlocks, letterDocument, letterFileName, longDate } from "../../src/lib/letter-export.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const HEADER = [
  "                     Republic of the Philippines\n                       Caraga State University\n                 Engineering and Construction Office\n                      Ampayon, Butuan City 8600",
  "24 November 2026",
  "Juan Dela Cruz\nContractor\nSchool Building\nProject code: PRJ-001",
  "Subject: Catch-up Plan Memorandum as of 24 November 2026",
  "Dear Mr./Ms. Dela Cruz:",
].join("\n\n");
const CLOSING = "Respectfully yours,\n\n\nEngineering and Construction Office\neco@example.edu";
const LETTER = {
  title: "Catch-up Plan Memorandum", subject: "Catch-up Plan Memorandum as of 24 November 2026", header: HEADER, status: "sent",
  memo_date: null, as_of: "2026-11-24", body: "",
  letter: `${HEADER}\n\nPlease find below the Catch-up Plan.\n\nActivities behind:\n   Code   Activity               Slippage\n   B2     Footing concrete       -50.00%\n\nPlan:\n   1. Add a second shift.\n   2. Bring a second\n      mixer.\n\n${CLOSING}`,
};
const text = (bytes) => Buffer.from(bytes).toString("latin1");

describe("memorandum letters as documents", () => {
  it("turns the letter head into centred lines, the subject and the salutation", () => {
    const blocks = headerBlocks(HEADER);
    assert.deepEqual(blocks.slice(0, 4).map((block) => block.type), ["subtitle", "title", "subtitle", "subtitle"]);
    assert.equal(blocks[4].text, "24 November 2026");
    assert.equal(blocks[6].bold, true);
    assert.equal(blocks[6].text, "SUBJECT: Catch-up Plan Memorandum as of 24 November 2026");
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
    const document = letterDocument(LETTER);
    const types = document.blocks.map((block) => block.type);
    assert.ok(types.includes("heading") && types.includes("bullets") && types.includes("preformatted"));
    assert.ok(document.blocks.some((block) => block.type === "title" && block.text === "CATCH-UP PLAN MEMORANDUM"));
    assert.match(document.blocks.at(-1).text, /^Respectfully yours,/);
    assert.equal(document.title, LETTER.subject);
    assert.equal(letterFileName(LETTER, "pdf"), "Catch-up Plan Memorandum - 2026-11-24.pdf");
    assert.equal(letterFileName({ ...LETTER, status: "draft" }, "docx"), "Catch-up Plan Memorandum - 2026-11-24 - draft.docx");
    assert.equal(longDate("2026-11-24"), "November 24, 2026");
    assert.equal(fileName(["a/b:c", null, "  "], "docx"), "a b c.docx");
  });

  it("is offered on the memoranda only (the Executive Report was removed)", () => {
    const memoranda = source("src/components/ProjectMemoranda.tsx");
    assert.match(memoranda, /<DownloadButtons document=\{\(\) => letterDocument\(item\)\}/);
    assert.doesNotMatch(memoranda, /Executive/);
  });
});

describe("DOCX and PDF files", () => {
  it("writes a ZIP with the Word parts", () => {
    assert.equal(crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
    const bytes = buildDocx(letterDocument(LETTER));
    assert.equal(text(bytes.slice(0, 2)), "PK");
    const content = text(bytes);
    for (const part of ["[Content_Types].xml", "word/document.xml", "word/styles.xml", "word/_rels/document.xml.rels", "word/footer1.xml"]) assert.ok(content.includes(part), part);
    assert.ok(content.includes("Add a second shift."));
    assert.equal(xmlEscape('a<b & "c"\u0001'), "a&lt;b &amp; &quot;c&quot;");
  });

  it("writes a PDF with a valid cross-reference table", () => {
    const content = text(buildPdf(letterDocument(LETTER)));
    assert.ok(content.startsWith("%PDF-1.4"));
    assert.ok(content.trimEnd().endsWith("%%EOF"));
    const startxref = Number(/startxref\n(\d+)/.exec(content)[1]);
    assert.equal(content.slice(startxref, startxref + 4), "xref");
    for (const [index, match] of [...content.slice(startxref).matchAll(/(\d{10}) 00000 n /g)].entries()) {
      const id = index + 1;
      assert.equal(content.slice(Number(match[1]), Number(match[1]) + `${id} 0 obj`.length), `${id} 0 obj`);
    }
    assert.ok(content.includes("(Plan) Tj"));
  });

  it("breaks pages and wraps text", () => {
    const pages = pdfPages([{ type: "preformatted", text: Array.from({ length: 200 }, (_, index) => `line ${index}`).join("\n") }]);
    assert.ok(pages.length >= 3);
    assert.ok(pages.at(-1).at(-1).includes(`(Page ${pages.length} of ${pages.length})`));
    for (const line of wrapText("word ".repeat(200), 100, 10)) assert.ok(line.length > 0 && line.length < 40);
    assert.equal(winAnsi("\u20b1100 \u2014 \u201cok\u201d \u4e2d"), "PHP 100 \u0097 \u0093ok\u0094 ?");
  });
});


describe("the Monthly Progress Report's letterhead and footer on the memoranda", () => {
  const jpeg = new Uint8Array(readFileSync(new URL(`../../public${LETTERHEAD_URL}`, import.meta.url)));
  const withImage = () => ({ ...letterDocument(LETTER), letterhead: { jpeg, ...LETTERHEAD_SIZE } });

  it("uses the logo letterhead cut from the report's template (a JPEG of the stated size)", () => {
    assert.deepEqual([...jpeg.slice(0, 3)], [0xff, 0xd8, 0xff]);
    const sof = Buffer.from(jpeg).indexOf(Buffer.from([0xff, 0xc0]));
    assert.ok(sof > 0, "baseline JPEG (DCTDecode in the PDF)");
    assert.deepEqual([Buffer.from(jpeg).readUInt16BE(sof + 7), Buffer.from(jpeg).readUInt16BE(sof + 5)], [LETTERHEAD_SIZE.width, LETTERHEAD_SIZE.height]);
  });

  it("keeps the letterhead text for when the image cannot be loaded, not in the body", () => {
    const document = letterDocument(LETTER);
    assert.ok(document.letterheadText.length > 0);
    assert.ok(!document.blocks.some((block) => block.text === document.letterheadText[1]));
    // Without the image, the text letterhead comes first in the files.
    assert.ok(text(buildPdf(document)).indexOf(`(${document.letterheadText[1]}) Tj`) > 0);
  });

  it("draws the letterhead on every PDF page and numbers them at the bottom right", () => {
    const long = { ...withImage(), blocks: [...withImage().blocks, { type: "preformatted", text: Array.from({ length: 150 }, (_, index) => `line ${index}`).join("\n") }] };
    const content = text(buildPdf(long));
    assert.ok(content.includes("/Filter /DCTDecode"));
    const pages = Number(/\/Count (\d+)/.exec(content)[1]);
    assert.ok(pages >= 2);
    assert.equal(content.match(/\/Im1 Do/g).length, pages);
    assert.ok(content.includes(`(Page ${pages} of ${pages}) Tj`));
    assert.ok(!content.includes(`(${long.letterheadText[1]}) Tj`), "no text letterhead under the image");
  });

  it("puts the letterhead in the Word header and Page X of Y at the bottom right", () => {
    const content = text(buildDocx(withImage()));
    for (const part of ["word/header1.xml", "word/_rels/header1.xml.rels", "word/media/letterhead.jpg", 'Extension="jpg"', 'r:id="rIdHeader"']) assert.ok(content.includes(part), part);
    assert.match(content, /<w:jc w:val="right"\/>.*PAGE .* of .*NUMPAGES/);
    assert.doesNotMatch(text(buildDocx(letterDocument(LETTER))), /header1\.xml/); // no image: no header part
  });

  it("loads the image only for documents with a letterhead", () => {
    const buttons = source("src/components/DownloadButtons.tsx");
    assert.match(buttons, /model\.letterheadText \? await loadLetterhead\(\) : undefined/);
  });
});

describe("the contractor's copy of a memorandum", () => {
  it("gets its title and date back from the subject", async () => {
    const { sentMemorandum } = await import("../../src/lib/letter-export.ts");
    const daily = sentMemorandum({ category: "daily_memorandum", subject: "Daily Safety Report / Toolbox Meeting Memo for 28 March 2026", body: "x", sent_at: "2026-11-26T01:00:00Z" });
    assert.deepEqual([daily.title, daily.memo_date, daily.as_of, daily.status], ["Daily Safety Report / Toolbox Meeting Memo", "2026-03-28", null, "sent"]);
    const plan = sentMemorandum({ category: "catch_up_plan", subject: "Catch-up Plan Memorandum as of 5 November 2026", body: "x", sent_at: "2026-11-26T01:00:00Z" });
    assert.deepEqual([plan.title, plan.memo_date, plan.as_of], ["Catch-up Plan Memorandum", null, "2026-11-05"]);
    const other = sentMemorandum({ category: "catch_up_plan", subject: "Something else", body: "x", sent_at: "2026-11-26T01:00:00Z" });
    assert.deepEqual([other.title, other.as_of], ["Catch-up Plan Memorandum", "2026-11-26"]);
  });

  it("is laid out as the manager's document: logo letterhead, no text letterhead in the body", async () => {
    const { letterDocument, sentMemorandum } = await import("../../src/lib/letter-export.ts");
    const body = "Republic of the Philippines\nCaraga State University\n\n26 November 2026\n\nlyza kyth\nContractor\n\nSubject: Daily Safety Report / Toolbox Meeting Memo for 28 March 2026\n\nDear Mr./Ms. kyth:\n\nPlease find below the memo.\n\nRespectfully yours,\n\n\nECO";
    const model = letterDocument(sentMemorandum({ category: "daily_memorandum", subject: "Daily Safety Report / Toolbox Meeting Memo for 28 March 2026", body, sent_at: "2026-11-26T01:00:00Z" }));
    assert.deepEqual(model.letterheadText, ["Republic of the Philippines", "Caraga State University"]);
    const texts = model.blocks.map((block) => block.text ?? "");
    assert.ok(!texts.some((text) => text.includes("Republic of the Philippines")));
    assert.ok(texts.includes("DAILY SAFETY REPORT / TOOLBOX MEETING MEMO") && texts.includes("For March 28, 2026"));
  });

  it("is shown to the contractor as that PDF, with Download PDF / DOCX", () => {
    const component = readFileSync(new URL("../../src/components/ContractorNotifications.tsx", import.meta.url), "utf8");
    assert.match(component, /<LetterPdfView model=\{model\} docxName=\{letterFileName\(memo, "docx"\)\} pdfName=\{letterFileName\(memo, "pdf"\)\}/);
    const view = readFileSync(new URL("../../src/components/LetterPdfView.tsx", import.meta.url), "utf8");
    assert.match(view, /<DownloadButtons document=\{model\}/);
    assert.match(view, /buildPdf\(letterhead \? \{ \.\.\.model, letterhead \} : model\)/);
  });
});
