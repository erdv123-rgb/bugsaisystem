// DOCX and PDF downloads of the memoranda (Daily Memos and the Catch-up Plan): each letter, as
// sent or as the draft's preview, laid out as a document (letterhead, title, the body's sections,
// lists and tables, and the closing) for src/lib/doc-export.ts. Only type imports, so these
// helpers are unit-tested.

import type { DocBlock, DocModel } from "./doc-export";

/** A safe file name: "Catch-up Plan Memorandum - 2026-11-24.pdf". */
export function fileName(parts: (string | null | undefined)[], extension: "docx" | "pdf"): string {
  const base = parts.filter((part): part is string => Boolean(part && part.trim())).join(" - ");
  const clean = base.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 150) || "document";
  return `${clean}.${extension}`;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** "2026-11-24" -> "November 24, 2026". */
export function longDate(value: string | null | undefined): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? "");
  if (!match) return value ?? "—";
  const name = MONTHS[Number(match[2]) - 1];
  return name ? `${name} ${Number(match[3])}, ${match[1]}` : (value ?? "—");
}

// --- Memoranda letters ------------------------------------------------------------------------------------
// The memoranda are plain-text letters (services/dss_documents.py): the head (letterhead lines,
// date, address, "Subject: ...", salutation, separated by blank lines), the body (paragraphs; a
// section starts with a "Heading:" line; lists are numbered or indented; tables keep their
// columns) and the closing. Downloaded, they are laid out as a formal document (below).

/** The letter head as blocks: the letterhead centred, then the date, address, subject and salutation. */
export function headerBlocks(header: string): DocBlock[] {
  const parts = header.split(/\n\s*\n/).map((part) => part.trim()).filter(Boolean);
  if (parts.length === 0) return [];
  const [letterhead, ...rest] = parts;
  const lines = letterhead.split("\n").map((line) => line.trim()).filter(Boolean);
  const blocks: DocBlock[] = lines.map((line, index) => (index === 1 ? { type: "title", text: line } : { type: "subtitle", text: line }));
  for (const part of rest) {
    const subject = /^Subject:\s*([\s\S]*)$/.exec(part);
    blocks.push(subject ? { type: "paragraph", text: `SUBJECT: ${subject[1].replace(/\s+/g, " ")}`, bold: true } : { type: "paragraph", text: part.split("\n").map((line) => line.trim()).join("\n") });
  }
  return blocks;
}

/** The closing ("Respectfully yours," and the office), kept line by line. */
export function closingBlocks(closing: string): DocBlock[] {
  return [{ type: "paragraph", text: closing.trim().replace(/\n{3,}/g, "\n\n") }];
}

const TABLE_LINE = /\S {2,}\S/; // columns: two or more spaces between words
const LIST_ITEM = /^\s*(?:\d+[.)]|[-*\u2022])\s+/;

/** The letter's body as headings, paragraphs, lists and (fixed-width) tables. */
export function bodyBlocks(body: string): DocBlock[] {
  const blocks: DocBlock[] = [];
  for (const chunk of body.replace(/\r/g, "").split(/\n\s*\n/)) {
    let lines = chunk.split("\n").filter((line) => line.trim());
    if (lines.length === 0) continue;
    const first = lines[0].trim();
    if (/^[^\s].{0,90}:$/.test(first) && !LIST_ITEM.test(lines[0])) {
      blocks.push({ type: "heading", text: first.slice(0, -1) });
      lines = lines.slice(1);
      if (lines.length === 0) continue;
    }
    if (lines.some((line) => TABLE_LINE.test(line.trim()) && !LIST_ITEM.test(line))) {
      const indent = Math.min(...lines.map((line) => line.length - line.trimStart().length));
      blocks.push({ type: "preformatted", text: lines.map((line) => line.slice(indent)).join("\n") });
    } else if (lines.some((line) => LIST_ITEM.test(line))) {
      const items: string[] = [];
      for (const line of lines) {
        if (LIST_ITEM.test(line) || items.length === 0) items.push(line.replace(LIST_ITEM, "").trim());
        else items[items.length - 1] += ` ${line.trim()}`;
      }
      blocks.push({ type: "bullets", items });
    } else {
      blocks.push({ type: "paragraph", text: lines.map((line) => line.trim()).join(" ") });
    }
  }
  return blocks;
}

type LetterLike = {
  title: string; subject: string | null; header: string | null; letter: string | null; body: string | null;
  memo_date: string | null; as_of: string | null; status: string;
};

/** A memorandum letter (as sent, or the draft's preview) as a formal document:
 *  letter head, the document's title and date, the body's sections and the closing. */
export function letterDocument(item: LetterLike, closing?: string | null): DocModel {
  const letter = (item.letter ?? "").replace(/\r/g, "");
  let header = item.header;
  let body = item.body ?? "";
  let close = closing ?? null;
  if (letter) {
    // The letter as sent: head, body and closing in one text.
    if (header && letter.startsWith(header)) {
      const after = letter.slice(header.length).replace(/^\n+/, "");
      const at = after.lastIndexOf("Respectfully yours,");
      body = at >= 0 ? after.slice(0, at) : after;
      close = at >= 0 ? after.slice(at) : close;
    } else {
      const at = letter.lastIndexOf("Respectfully yours,");
      const salutation = letter.search(/\n(Dear [^\n]*:)\n/);
      if (salutation >= 0) {
        const end = letter.indexOf("\n", salutation + 1);
        header = letter.slice(0, end);
        body = letter.slice(end + 1, at >= 0 ? at : undefined);
      } else body = at >= 0 ? letter.slice(0, at) : letter;
      close = at >= 0 ? letter.slice(at) : close;
    }
  }
  const dated = item.memo_date ?? item.as_of;
  const blocks: DocBlock[] = [
    ...(header ? headerBlocks(header) : []),
    { type: "title", text: item.title.toUpperCase() },
    ...(dated ? [{ type: "subtitle" as const, text: `${item.memo_date ? "For" : "As of"} ${longDate(dated)}` }] : []),
    ...bodyBlocks(body),
    ...(close ? closingBlocks(close) : []),
  ];
  return { title: item.subject ?? item.title, blocks };
}

export function letterFileName(item: LetterLike, extension: "docx" | "pdf"): string {
  return fileName([item.title, item.memo_date ?? item.as_of, item.status === "sent" ? null : "draft"], extension);
}
