// DOCX and PDF downloads of the memoranda (Daily Memos and the Catch-up Plan), built in the browser from a
// small document model (title, headings, paragraphs, bullets, field lists, tables and
// fixed-width text). No libraries: the DOCX is a minimal WordprocessingML package in a stored
// (uncompressed) ZIP and the PDF uses the standard Helvetica and Courier fonts (A4). No framework
// imports, so these helpers are unit-tested.

export type DocColumn = { label: string; width: number; align?: "left" | "right" };

export type DocBlock =
  | { type: "title"; text: string }
  | { type: "subtitle"; text: string }
  | { type: "heading"; text: string }
  | { type: "paragraph"; text: string; bold?: boolean }
  | { type: "bullets"; items: string[] }
  | { type: "fields"; rows: [string, string][] }
  | { type: "table"; columns: DocColumn[]; rows: string[][]; boldLastRow?: boolean }
  /** Plain text whose lines and spacing are kept (a letter as sent), in a fixed-width font. */
  | { type: "preformatted"; text: string };

/** The office letterhead image (the logos of the Monthly Progress Report), a baseline JPEG. */
export type Letterhead = { jpeg: Uint8Array; width: number; height: number };

export type DocModel = {
  title: string;
  blocks: DocBlock[];
  /** Drawn at the top of every page (as on the Monthly Progress Report). */
  letterhead?: Letterhead;
  /** The letterhead as text lines, used when there is no image (the second line is the title). */
  letterheadText?: string[];
};

/** The letterhead image served with the app (cut from the Monthly Progress Report template). */
export const LETTERHEAD_URL = "/forms/templates/letterhead.jpg";
export const LETTERHEAD_SIZE = { width: 1397, height: 237 };

/** The blocks with the text letterhead first when there is no letterhead image. */
function withTextLetterhead(model: DocModel): DocBlock[] {
  if (model.letterhead || !model.letterheadText?.length) return model.blocks;
  const head: DocBlock[] = model.letterheadText.map((line, index) => (index === 1 ? { type: "title", text: line } : { type: "subtitle", text: line }));
  return [...head, ...model.blocks];
}

export const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
export const PDF_TYPE = "application/pdf";

// --- ZIP (stored, no compression) -----------------------------------------------------------------

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = CRC_TABLE[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

/** A ZIP archive of the files (UTF-8 names, stored). */
export function zip(files: { name: string; data: Uint8Array }[]): Uint8Array {
  const encoder = new TextEncoder();
  const local: Uint8Array[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  for (const file of files) {
    const name = encoder.encode(file.name);
    const crc = crc32(file.data);
    const header = new DataView(new ArrayBuffer(30));
    header.setUint32(0, 0x04034b50, true);
    header.setUint16(4, 20, true);
    header.setUint16(6, 0x0800, true); // UTF-8 names
    header.setUint16(8, 0, true); // stored
    header.setUint16(10, 0, true);
    header.setUint16(12, 0x21, true); // 1980-01-01
    header.setUint32(14, crc, true);
    header.setUint32(18, file.data.length, true);
    header.setUint32(22, file.data.length, true);
    header.setUint16(26, name.length, true);
    header.setUint16(28, 0, true);
    local.push(new Uint8Array(header.buffer), name, file.data);

    const entry = new DataView(new ArrayBuffer(46));
    entry.setUint32(0, 0x02014b50, true);
    entry.setUint16(4, 20, true);
    entry.setUint16(6, 20, true);
    entry.setUint16(8, 0x0800, true);
    entry.setUint16(10, 0, true);
    entry.setUint16(12, 0, true);
    entry.setUint16(14, 0x21, true);
    entry.setUint32(16, crc, true);
    entry.setUint32(20, file.data.length, true);
    entry.setUint32(24, file.data.length, true);
    entry.setUint16(28, name.length, true);
    entry.setUint32(42, offset, true);
    central.push(new Uint8Array(entry.buffer), name);
    offset += 30 + name.length + file.data.length;
  }
  const centralSize = central.reduce((sum, part) => sum + part.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, centralSize, true);
  end.setUint32(16, offset, true);
  return concat([...local, ...central, new Uint8Array(end.buffer)]);
}

function concat(parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

// --- DOCX -------------------------------------------------------------------------------------------

const PAGE_TEXT_TWIPS = 9638; // A4 (11906) minus 2 x 1134 (2 cm) margins

export function xmlEscape(text: string): string {
  return text
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

type RunStyle = { bold?: boolean; size?: number; mono?: boolean; color?: string };

function run(text: string, style: RunStyle = {}): string {
  const props = [
    style.mono ? '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/>' : "",
    style.bold ? "<w:b/>" : "",
    style.color ? `<w:color w:val="${style.color}"/>` : "",
    style.size ? `<w:sz w:val="${style.size}"/><w:szCs w:val="${style.size}"/>` : "",
  ].join("");
  const lines = text.split("\n");
  const body = lines.map((line, index) => `${index > 0 ? "<w:br/>" : ""}<w:t xml:space="preserve">${xmlEscape(line)}</w:t>`).join("");
  return `<w:r>${props ? `<w:rPr>${props}</w:rPr>` : ""}${body}</w:r>`;
}

function paragraph(content: string, options: { align?: "center" | "right"; before?: number; after?: number; indent?: number; keepNext?: boolean; numbered?: boolean } = {}): string {
  const props = [
    options.keepNext ? "<w:keepNext/>" : "",
    options.numbered ? '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' : "",
    `<w:spacing w:before="${options.before ?? 0}" w:after="${options.after ?? 80}"/>`,
    options.indent ? `<w:ind w:left="${options.indent}"/>` : "",
    options.align ? `<w:jc w:val="${options.align}"/>` : "",
  ].join("");
  return `<w:p><w:pPr>${props}</w:pPr>${content}</w:p>`;
}

function cell(text: string, width: number, options: { bold?: boolean; shade?: boolean; align?: "left" | "right" } = {}): string {
  const shade = options.shade ? '<w:shd w:val="clear" w:color="auto" w:fill="E7E6E1"/>' : "";
  const content = paragraph(run(text, { bold: options.bold, size: 18 }), { after: 0, align: options.align === "right" ? "right" : undefined });
  return `<w:tc><w:tcPr><w:tcW w:w="${width}" w:type="dxa"/>${shade}</w:tcPr>${content}</w:tc>`;
}

function table(columns: DocColumn[], rows: string[][], options: { header: boolean; boldLastRow?: boolean; borders: boolean }): string {
  const total = columns.reduce((sum, column) => sum + column.width, 0) || 1;
  const widths = columns.map((column) => Math.round((column.width / total) * PAGE_TEXT_TWIPS));
  const border = options.borders ? "single" : "nil";
  const borders = ["top", "left", "bottom", "right", "insideH", "insideV"].map((side) => `<w:${side} w:val="${border}" w:sz="4" w:space="0" w:color="9A9890"/>`).join("");
  const grid = widths.map((width) => `<w:gridCol w:w="${width}"/>`).join("");
  const header = options.header
    ? `<w:tr><w:trPr><w:tblHeader/></w:trPr>${columns.map((column, index) => cell(column.label, widths[index], { bold: true, shade: true, align: column.align })).join("")}</w:tr>`
    : "";
  const body = rows.map((row, rowIndex) => {
    const bold = options.boldLastRow && rowIndex === rows.length - 1;
    return `<w:tr><w:trPr><w:cantSplit/></w:trPr>${columns.map((column, index) => cell(row[index] ?? "", widths[index], { bold: bold || (!options.header && index === 0), align: column.align })).join("")}</w:tr>`;
  }).join("");
  return `<w:tbl><w:tblPr><w:tblW w:w="${PAGE_TEXT_TWIPS}" w:type="dxa"/><w:tblBorders>${borders}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>${grid}</w:tblGrid>${header}${body}</w:tbl>${paragraph("", { after: 60 })}`;
}

/** The body of word/document.xml for the blocks. */
export function docxBody(blocks: DocBlock[]): string {
  return blocks.map((block) => {
    switch (block.type) {
      case "title":
        return paragraph(run(block.text, { bold: true, size: 32 }), { align: "center", after: 60 });
      case "subtitle":
        return paragraph(run(block.text, { size: 20, color: "55534C" }), { align: "center", after: 60 });
      case "heading":
        return paragraph(run(block.text, { bold: true, size: 24, color: "1F3A2E" }), { before: 240, after: 100, keepNext: true });
      case "paragraph":
        return paragraph(run(block.text, { bold: block.bold, size: 20 }), { after: 120 });
      case "bullets":
        return block.items.map((item) => paragraph(run(item, { size: 20 }), { numbered: true, after: 60 })).join("");
      case "fields":
        return table([{ label: "", width: 35 }, { label: "", width: 65 }], block.rows, { header: false, borders: false });
      case "table":
        return table(block.columns, block.rows, { header: true, boldLastRow: block.boldLastRow, borders: true });
      case "preformatted":
        return block.text.split("\n").map((line) => paragraph(run(line, { mono: true, size: 18 }), { after: 0 })).join("");
    }
  }).join("");
}

const W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"';

/** The .docx file of the document. */
export function buildDocx(model: DocModel): Uint8Array {
  const encoder = new TextEncoder();
  const xml = (text: string) => encoder.encode(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n${text}`);
  // Footer as on the Monthly Progress Report: "Page X of Y" at the bottom right.
  const field = (instr: string) => `<w:fldSimple w:instr=" ${instr} "><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>`;
  const footer = `<w:ftr ${W_NS}><w:p><w:pPr><w:jc w:val="right"/></w:pPr>${run("Page ", { size: 18 })}${field("PAGE")}${run(" of ", { size: 18 })}${field("NUMPAGES")}</w:p></w:ftr>`;
  const head = model.letterhead;
  // The letterhead across the text width at the top of every page (header part), the text below it.
  const headCx = Math.round((PAGE_TEXT_TWIPS / 1440) * 914400);
  const headCy = head ? Math.round(headCx * (head.height / head.width)) : 0;
  const headTwips = Math.round((headCy / 914400) * 1440);
  const header = head
    ? `<w:hdr ${W_NS} xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:p><w:pPr><w:spacing w:after="0"/></w:pPr><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="${headCx}" cy="${headCy}"/><wp:docPr id="1" name="Letterhead"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="letterhead.jpg"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rIdLetterhead"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="${headCx}" cy="${headCy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p></w:hdr>`
    : "";
  const top = head ? 567 + headTwips + 340 : 1134;
  const headerRef = head ? '<w:headerReference w:type="default" r:id="rIdHeader"/>' : "";
  const document = `<w:document ${W_NS}><w:body>${docxBody(withTextLetterhead(model))}<w:sectPr>${headerRef}<w:footerReference w:type="default" r:id="rIdFooter"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="${top}" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr></w:body></w:document>`;
  const styles = `<w:styles ${W_NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:eastAsia="Arial"/><w:sz w:val="20"/><w:szCs w:val="20"/><w:lang w:val="en-PH"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="80" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>`;
  const numbering = `<w:numbering ${W_NS}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>`;
  const types = `<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="jpg" ContentType="image/jpeg"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/><Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>${head ? '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>' : ""}<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>`;
  const rels = `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>`;
  const documentRels = `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/><Relationship Id="rIdNumbering" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/><Relationship Id="rIdFooter" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>${head ? '<Relationship Id="rIdHeader" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>' : ""}</Relationships>`;
  const headerRels = `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rIdLetterhead" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/letterhead.jpg"/></Relationships>`;
  const core = `<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>${xmlEscape(model.title)}</dc:title></cp:coreProperties>`;
  return zip([
    { name: "[Content_Types].xml", data: xml(types) },
    { name: "_rels/.rels", data: xml(rels) },
    { name: "docProps/core.xml", data: xml(core) },
    { name: "word/document.xml", data: xml(document) },
    { name: "word/styles.xml", data: xml(styles) },
    { name: "word/numbering.xml", data: xml(numbering) },
    { name: "word/footer1.xml", data: xml(footer) },
    { name: "word/_rels/document.xml.rels", data: xml(documentRels) },
    ...(head
      ? [
        { name: "word/header1.xml", data: xml(header) },
        { name: "word/_rels/header1.xml.rels", data: xml(headerRels) },
        { name: "word/media/letterhead.jpg", data: head.jpeg },
      ]
      : []),
  ]);
}

// --- PDF --------------------------------------------------------------------------------------------

// Helvetica advance widths (1/1000 em) for the characters 32..126 (the standard AFM).
const HELVETICA = [
  278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556,
  278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667,
  611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833,
  556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
];
const BOLD_FACTOR = 1.07; // Helvetica-Bold is a little wider; enough for line breaking

// Unicode characters the standard fonts have in WinAnsiEncoding (others become "?").
const WIN_ANSI: Record<string, number> = {
  "€": 0x80, "‚": 0x82, "ƒ": 0x83, "„": 0x84, "…": 0x85, "†": 0x86, "‡": 0x87, "ˆ": 0x88,
  "‰": 0x89, "Š": 0x8a, "‹": 0x8b, "Œ": 0x8c, "Ž": 0x8e, "‘": 0x91, "’": 0x92, "“": 0x93,
  "”": 0x94, "•": 0x95, "–": 0x96, "—": 0x97, "˜": 0x98, "™": 0x99, "š": 0x9a, "›": 0x9b,
  "œ": 0x9c, "ž": 0x9e, "Ÿ": 0x9f,
};

/** The text as WinAnsi bytes (one char per byte, line breaks kept); the peso sign is written "PHP ". */
export function winAnsi(text: string): string {
  let out = "";
  for (const char of text.replace(/₱\s?/g, "PHP ").replace(/\t/g, "    ")) {
    const code = char.codePointAt(0) ?? 63;
    if (code === 10 || (code >= 32 && code <= 126) || (code >= 160 && code <= 255)) out += char;
    else if (WIN_ANSI[char] !== undefined) out += String.fromCharCode(WIN_ANSI[char]);
    else if (code >= 32) out += "?";
  }
  return out;
}

type Font = "regular" | "bold" | "mono";
const FONT_NAMES: Record<Font, string> = { regular: "F1", bold: "F2", mono: "F3" };

/** Width in points of WinAnsi text. */
export function textWidth(text: string, size: number, font: Font = "regular"): number {
  if (font === "mono") return text.length * 0.6 * size;
  let units = 0;
  for (const char of text) {
    const code = char.charCodeAt(0);
    units += code >= 32 && code <= 126 ? HELVETICA[code - 32] : 556;
  }
  return (units * size * (font === "bold" ? BOLD_FACTOR : 1)) / 1000;
}

/** The text broken into lines no wider than the width (words longer than a line are split). */
export function wrapText(text: string, width: number, size: number, font: Font = "regular"): string[] {
  const lines: string[] = [];
  for (const source of winAnsi(text).split("\n")) {
    let line = "";
    for (const word of source.split(/ +/)) {
      let piece = word;
      while (textWidth(piece, size, font) > width && piece.length > 1) {
        // Split a word that does not fit on a line of its own.
        if (line) {
          lines.push(line);
          line = "";
        }
        let cut = piece.length - 1;
        while (cut > 1 && textWidth(piece.slice(0, cut), size, font) > width) cut--;
        lines.push(piece.slice(0, cut));
        piece = piece.slice(cut);
      }
      const candidate = line ? `${line} ${piece}` : piece;
      if (textWidth(candidate, size, font) <= width) line = candidate;
      else {
        lines.push(line);
        line = piece;
      }
    }
    lines.push(line);
  }
  return lines;
}

const pdfString = (text: string) => `(${text.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)").replace(/\r/g, "")})`;
const n = (value: number) => (Math.round(value * 100) / 100).toString();

const PAGE = { width: 595.28, height: 841.89, margin: 50 };
const CONTENT_WIDTH = PAGE.width - 2 * PAGE.margin;
const BOTTOM = PAGE.margin + 20; // room for the page number

class PdfPages {
  pages: string[][] = [];
  y = 0;
  top: number;

  /** top: where the text starts on each page (below the letterhead, if any). */
  constructor(top = PAGE.height - PAGE.margin) {
    this.top = top;
    this.newPage();
  }

  get ops(): string[] {
    return this.pages[this.pages.length - 1];
  }

  newPage() {
    this.pages.push([]);
    this.y = this.top;
  }

  /** Starts a new page unless the height still fits on this one. */
  need(height: number) {
    if (this.y - height < BOTTOM && this.y < this.top) this.newPage();
  }

  text(x: number, y: number, text: string, size: number, font: Font, gray = 0) {
    if (!text) return;
    this.ops.push(`${n(gray)} g BT /${FONT_NAMES[font]} ${n(size)} Tf ${n(x)} ${n(y)} Td ${pdfString(text)} Tj ET`);
  }

  rect(x: number, y: number, width: number, height: number, fill: number | null, stroke: boolean) {
    if (fill !== null) this.ops.push(`${n(fill)} g ${n(x)} ${n(y)} ${n(width)} ${n(height)} re f`);
    if (stroke) this.ops.push(`0.6 G 0.5 w ${n(x)} ${n(y)} ${n(width)} ${n(height)} re S`);
  }

  line(x1: number, y1: number, x2: number, y2: number) {
    this.ops.push(`0.6 G 0.5 w ${n(x1)} ${n(y1)} m ${n(x2)} ${n(y2)} l S`);
  }

  /** Lines of text from the current position, breaking pages as needed. */
  lines(lines: string[], x: number, size: number, font: Font, leading: number, align: "left" | "center" = "left", gray = 0) {
    for (const line of lines) {
      this.need(leading);
      this.y -= leading;
      const at = align === "center" ? PAGE.margin + (CONTENT_WIDTH - textWidth(line, size, font)) / 2 : x;
      this.text(at, this.y + leading * 0.25, line, size, font, gray);
    }
  }
}

function pdfTable(pages: PdfPages, columns: DocColumn[], rows: string[][], options: { header: boolean; boldLastRow?: boolean; borders: boolean }) {
  const total = columns.reduce((sum, column) => sum + column.width, 0) || 1;
  const widths = columns.map((column) => (column.width / total) * CONTENT_WIDTH);
  const size = 8.5, leading = 11, pad = 3.5;
  const cellFont = (rowIndex: number, columnIndex: number): Font =>
    (options.boldLastRow && rowIndex === rows.length - 1) || (!options.header && columnIndex === 0) ? "bold" : "regular";
  const measure = (cells: string[], font: (index: number) => Font) =>
    cells.map((value, index) => wrapText(value ?? "", widths[index] - 2 * pad, size, font(index)));

  const draw = (cells: string[][], fonts: (index: number) => Font, fill: number | null) => {
    const height = Math.max(1, ...cells.map((lines) => lines.length)) * leading + 2 * pad;
    const top = pages.y;
    let x = PAGE.margin;
    if (fill !== null) pages.rect(x, top - height, CONTENT_WIDTH, height, fill, false);
    cells.forEach((lines, index) => {
      if (options.borders) pages.rect(x, top - height, widths[index], height, null, true);
      lines.forEach((line, lineIndex) => {
        const font = fonts(index);
        const align = columns[index].align === "right";
        const at = align ? x + widths[index] - pad - textWidth(line, size, font) : x + pad;
        pages.text(at, top - pad - (lineIndex + 1) * leading + 2.5, line, size, font);
      });
      x += widths[index];
    });
    pages.y = top - height;
  };

  const headerCells = options.header ? measure(columns.map((column) => column.label), () => "bold") : null;
  const headerHeight = headerCells ? Math.max(...headerCells.map((lines) => lines.length)) * leading + 2 * pad : 0;
  const drawHeader = () => headerCells && draw(headerCells, () => "bold", 0.9);

  pages.need(headerHeight + leading + 2 * pad);
  drawHeader();
  rows.forEach((row, rowIndex) => {
    const cells = measure(columns.map((_, index) => row[index] ?? ""), (index) => cellFont(rowIndex, index));
    const height = Math.max(1, ...cells.map((lines) => lines.length)) * leading + 2 * pad;
    if (pages.y - height < BOTTOM) {
      pages.newPage();
      drawHeader();
    }
    draw(cells, (index) => cellFont(rowIndex, index), null);
  });
  pages.y -= 8;
}

// The letterhead across the text width, LETTERHEAD_TOP below the page's top edge.
const LETTERHEAD_TOP = 28;
const letterheadHeight = (head: Letterhead) => CONTENT_WIDTH * (head.height / head.width);

/** The PDF pages' content streams for the blocks (one array of operators per page). With a
 *  letterhead the text starts below it (the image itself is placed by buildPdf). */
export function pdfPages(blocks: DocBlock[], letterhead?: Letterhead): string[][] {
  const pages = new PdfPages(letterhead ? PAGE.height - LETTERHEAD_TOP - letterheadHeight(letterhead) - 18 : undefined);
  for (const block of blocks) {
    switch (block.type) {
      case "title":
        pages.lines(wrapText(block.text, CONTENT_WIDTH, 16, "bold"), PAGE.margin, 16, "bold", 20, "center");
        break;
      case "subtitle":
        pages.lines(wrapText(block.text, CONTENT_WIDTH, 10), PAGE.margin, 10, "regular", 13, "center", 0.33);
        break;
      case "heading":
        pages.need(48); // keep the heading with what follows
        pages.y -= 10;
        pages.lines(wrapText(block.text, CONTENT_WIDTH, 12, "bold"), PAGE.margin, 12, "bold", 16, "left", 0.12);
        pages.line(PAGE.margin, pages.y + 1, PAGE.margin + CONTENT_WIDTH, pages.y + 1);
        pages.y -= 6;
        break;
      case "paragraph": {
        const font: Font = block.bold ? "bold" : "regular";
        pages.lines(wrapText(block.text, CONTENT_WIDTH, 10, font), PAGE.margin, 10, font, 13.5);
        pages.y -= 6;
        break;
      }
      case "bullets":
        for (const item of block.items) {
          const lines = wrapText(item, CONTENT_WIDTH - 14, 10);
          pages.need(13.5);
          pages.text(PAGE.margin + 2, pages.y - 13.5 * 0.75, "\u0095", 10, "regular");
          pages.lines(lines, PAGE.margin + 14, 10, "regular", 13.5);
          pages.y -= 2;
        }
        pages.y -= 4;
        break;
      case "fields":
        pdfTable(pages, [{ label: "", width: 35 }, { label: "", width: 65 }], block.rows, { header: false, borders: false });
        break;
      case "table":
        pdfTable(pages, block.columns, block.rows, { header: true, boldLastRow: block.boldLastRow, borders: true });
        break;
      case "preformatted": {
        // Courier 9 pt: 91 characters per line; longer lines wrap.
        const perLine = Math.floor(CONTENT_WIDTH / (0.6 * 9));
        const lines = winAnsi(block.text).split("\n").flatMap((line) => {
          const parts: string[] = [];
          for (let at = 0; at < line.length; at += perLine) parts.push(line.slice(at, at + perLine));
          return parts.length ? parts : [""];
        });
        pages.lines(lines, PAGE.margin, 9, "mono", 11.5);
        break;
      }
    }
  }
  const total = pages.pages.length;
  // As on the Monthly Progress Report: "Page X of Y" at the bottom right.
  pages.pages.forEach((ops, index) => {
    const label = `Page ${index + 1} of ${total}`;
    ops.push(`0 g BT /F1 9 Tf ${n(PAGE.width - PAGE.margin - textWidth(label, 9))} ${n(PAGE.margin - 14)} Td ${pdfString(label)} Tj ET`);
  });
  return pages.pages;
}

/** The .pdf file of the document. */
export function buildPdf(model: DocModel): Uint8Array {
  const head = model.letterhead;
  const pages = pdfPages(withTextLetterhead(model), head);
  const objects: string[] = [];
  const font = (name: string) => `<< /Type /Font /Subtype /Type1 /BaseFont /${name} /Encoding /WinAnsiEncoding >>`;
  objects[1] = "<< /Type /Catalog /Pages 2 0 R >>";
  objects[3] = font("Helvetica");
  objects[4] = font("Helvetica-Bold");
  objects[5] = font("Courier");
  objects[6] = `<< /Title ${pdfString(winAnsi(model.title))} /Producer (Construction Monitoring) >>`;
  const first = head ? 8 : 7;
  let draw = "";
  let xobject = "";
  if (head) {
    // The JPEG as it is (DCTDecode); its bytes go into the file one character per byte.
    let data = "";
    for (const byte of head.jpeg) data += String.fromCharCode(byte);
    objects[7] = `<< /Type /XObject /Subtype /Image /Width ${head.width} /Height ${head.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${head.jpeg.length} >>\nstream\n${data}\nendstream`;
    const height = letterheadHeight(head);
    draw = `q ${n(CONTENT_WIDTH)} 0 0 ${n(height)} ${n(PAGE.margin)} ${n(PAGE.height - LETTERHEAD_TOP - height)} cm /Im1 Do Q\n`;
    xobject = " /XObject << /Im1 7 0 R >>";
  }
  const kids: string[] = [];
  pages.forEach((ops, index) => {
    const pageId = first + index * 2, contentId = pageId + 1;
    const stream = draw + ops.join("\n");
    objects[pageId] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE.width} ${PAGE.height}] /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >>${xobject} >> /Contents ${contentId} 0 R >>`;
    objects[contentId] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`;
    kids.push(`${pageId} 0 R`);
  });
  objects[2] = `<< /Type /Pages /Kids [${kids.join(" ")}] /Count ${pages.length} >>`;

  let out = "%PDF-1.4\n%âãÏÓ\n";
  const offsets: number[] = [];
  for (let id = 1; id < objects.length; id++) {
    offsets[id] = out.length;
    out += `${id} 0 obj\n${objects[id]}\nendobj\n`;
  }
  const xref = out.length;
  out += `xref\n0 ${objects.length}\n0000000000 65535 f \n`;
  for (let id = 1; id < objects.length; id++) out += `${String(offsets[id]).padStart(10, "0")} 00000 n \n`;
  out += `trailer\n<< /Size ${objects.length} /Root 1 0 R /Info 6 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  // Every character is one byte (WinAnsi), so the offsets above are byte offsets.
  const bytes = new Uint8Array(out.length);
  for (let index = 0; index < out.length; index++) bytes[index] = out.charCodeAt(index) & 0xff;
  return bytes;
}

/** Saves the bytes as a file (browser only). */
export function downloadFile(bytes: Uint8Array, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadDocx(model: DocModel, name: string) {
  downloadFile(buildDocx(model), name, DOCX_TYPE);
}

export function downloadPdf(model: DocModel, name: string) {
  downloadFile(buildPdf(model), name, PDF_TYPE);
}

let letterheadRequest: Promise<Letterhead | undefined> | null = null;

/** The letterhead image (browser only; fetched once). Undefined when it cannot be loaded, so the
 *  document falls back to the text letterhead. */
export function loadLetterhead(): Promise<Letterhead | undefined> {
  letterheadRequest ??= fetch(LETTERHEAD_URL)
    .then(async (response) => (response.ok ? { jpeg: new Uint8Array(await response.arrayBuffer()), ...LETTERHEAD_SIZE } : undefined))
    .catch(() => undefined)
    .then((result) => {
      if (!result) letterheadRequest = null; // try again next time
      return result;
    });
  return letterheadRequest;
}
