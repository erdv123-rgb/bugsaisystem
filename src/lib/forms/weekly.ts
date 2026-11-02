// Page 1 of the Weekly Accomplishment Report (SD-ECO-ECO-009): where the accomplishments and the
// concern rows go when they need more room than the printed form gives. The page image is cut
// just above the bottom border of the accomplishments box and of each concern row; each cut
// opens by the extra height its section needs (filled with that row's border pattern), moving
// everything below it down into the blank space above the footer. Text first keeps the form's
// size and spacing; if it does not fit, everything uses a slightly smaller size; only if that
// still does not fit do the remaining items go to a continuation sheet. No imports, so the tests
// can load it. Positions are in points of the 612 x 936 page.

export const PAGE_W = 612;
export const PAGE_H = 936;
/** The official rows end here (the "Noted by" signatory); below is blank down to the footer. */
export const CONTENT_END = 684;
export const FOOTER_TOP = 888;
/** The blank space the sections may take (the page keeps a small margin above the footer). */
export const MAX_EXTRA = 200;

export const BOX = { cut: 376.8, firstRow: 326.4, textX: [108, 545] as const, bulletX: [91, 104] as const, printedRows: 4, printedPitch: 13.67 };
/** The four concern rows (Issues/ Risk, Constraints, Mitigation, Look ahead): value cell top, bottom, cut. */
export const CONCERN_ROWS: { top: number; bottom: number; cut: number }[] = [
  { top: 407.5, bottom: 432.5, cut: 430.4 },
  { top: 432.5, bottom: 460.5, cut: 458.4 },
  { top: 460.5, bottom: 485.5, cut: 483.2 },
  { top: 485.5, bottom: 511.5, cut: 509.2 },
];
export const CONCERN_X = [194, 548] as const;
export const CONCERN_PAD = 2;
export const CONTINUED = "(continued on the continuation sheet)";

export type WeeklyMode = { name: "normal" | "compact"; boxFont: number; boxPitch: number; rowFont: number; rowLine: number };
export const MODES: WeeklyMode[] = [
  { name: "normal", boxFont: 8.5, boxPitch: 13.67, rowFont: 8.5, rowLine: 10.5 },
  { name: "compact", boxFont: 7.5, boxPitch: 10.5, rowFont: 7.5, rowLine: 9.2 },
];

/** Average character width of the form's font (Nunito) in em, rounded up so lines never overflow. */
const CHAR_EM = 0.56;

/** One printed line: its text, the item it belongs to, and whether it starts that item. */
export type WeeklyLine = { text: string; item: number; first: boolean };
export type WeeklySection = { lines: WeeklyLine[]; extra: number };
export type ContinuedItems = { section: number; items: number[] };
export type WeeklyLayout = {
  mode: WeeklyMode;
  accomplishments: WeeklySection;
  rows: WeeklySection[];
  /** Where the page opens (points of the original page) and by how much, top to bottom. */
  cuts: { at: number; extra: number; strip: "box" | "row" }[];
  /** Items that did not fit on page 1, per section (0: accomplishments, 1-4: the concern rows). */
  continued: ContinuedItems[];
};

/** Splits a text into lines of at most the characters that fit the width at that size. */
export function wrapText(text: string, width: number, fontSize: number): string[] {
  const max = Math.max(10, Math.floor(width / (fontSize * CHAR_EM)));
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    for (let rest = word; rest; ) {
      const candidate = line ? `${line} ${rest}` : rest;
      if (candidate.length <= max) {
        line = candidate;
        rest = "";
      } else if (line) {
        lines.push(line);
        line = "";
      } else {
        lines.push(rest.slice(0, max)); // one word longer than a line
        rest = rest.slice(max);
      }
    }
  }
  if (line) lines.push(line);
  return lines;
}

function itemLines(items: string[], width: number, fontSize: number, bullets: boolean): WeeklyLine[][] {
  // A row with several concerns marks each one; a single concern is written as it is.
  const marked = bullets && items.length > 1;
  return items.map((text, item) =>
    wrapText(marked ? `• ${text}` : text, width, fontSize).map((line, index) => ({ text: line, item, first: index === 0 })),
  );
}

const boxWidth = BOX.textX[1] - BOX.textX[0];
const rowWidth = CONCERN_X[1] - CONCERN_X[0];
const boxBase = BOX.printedRows * BOX.printedPitch;
const rowBase = (index: number) => CONCERN_ROWS[index].bottom - CONCERN_ROWS[index].top;

function boxExtra(lines: number, mode: WeeklyMode): number {
  return Math.max(0, lines * mode.boxPitch - boxBase);
}

function rowExtra(index: number, lines: number, mode: WeeklyMode): number {
  return lines === 0 ? 0 : Math.max(0, 2 * CONCERN_PAD + lines * mode.rowLine - rowBase(index));
}

function finish(mode: WeeklyMode, accomplishments: WeeklySection, rows: WeeklySection[], continued: ContinuedItems[]): WeeklyLayout {
  const cuts = [
    { at: BOX.cut, extra: accomplishments.extra, strip: "box" as const },
    ...rows.map((row, index) => ({ at: CONCERN_ROWS[index].cut, extra: row.extra, strip: "row" as const })),
  ].filter((cut) => cut.extra > 0);
  return { mode, accomplishments, rows, cuts, continued };
}

/**
 * accomplishments: the bullet lines; rows: the items of the four concern rows (the last is the
 * look-ahead). Everything stays on page 1 when it fits, at the form's size or else the compact
 * one; otherwise each section, top to bottom, keeps the whole items that fit in what is left of
 * MAX_EXTRA and ends with CONTINUED, and the other items go to the continuation sheet.
 */
export function layoutWeekly(accomplishments: string[], rows: string[][]): WeeklyLayout {
  for (const mode of MODES) {
    const box = itemLines(accomplishments, boxWidth, mode.boxFont, false).flat();
    const cells = rows.map((items) => itemLines(items, rowWidth, mode.rowFont, true).flat());
    const extras = [boxExtra(box.length, mode), ...cells.map((lines, index) => rowExtra(index, lines.length, mode))];
    if (extras.reduce((sum, extra) => sum + extra, 0) <= MAX_EXTRA) {
      return finish(mode, { lines: box, extra: extras[0] }, cells.map((lines, index) => ({ lines, extra: extras[index + 1] })), []);
    }
  }

  const mode = MODES[MODES.length - 1];
  let budget = MAX_EXTRA;
  const continued: ContinuedItems[] = [];
  const fit = (section: number, items: WeeklyLine[][], capacity: number): WeeklyLine[] => {
    if (items.flat().length <= capacity) return items.flat();
    const kept: WeeklyLine[] = [];
    let index = 0;
    while (index < items.length && kept.length + items[index].length <= capacity - 1) kept.push(...items[index++]);
    continued.push({ section, items: items.slice(index).map((_, offset) => index + offset) });
    return [...kept, { text: CONTINUED, item: -1, first: true }];
  };

  const boxLines = fit(0, itemLines(accomplishments, boxWidth, mode.boxFont, false), Math.floor((boxBase + budget) / mode.boxPitch));
  const box = { lines: boxLines, extra: boxExtra(boxLines.length, mode) };
  budget -= box.extra;
  const cells = rows.map((items, index) => {
    const capacity = Math.floor((rowBase(index) + budget - 2 * CONCERN_PAD) / mode.rowLine);
    const lines = fit(index + 1, itemLines(items, rowWidth, mode.rowFont, true), Math.max(1, capacity));
    const extra = rowExtra(index, lines.length, mode);
    budget -= extra;
    return { lines, extra };
  });
  return finish(mode, box, cells, continued);
}

/**
 * Fixed-height cells (the Monthly Progress Report's concern rows, which cannot grow): the items of
 * each cell at the form's size, else the compact one; if they still do not fit, each cell keeps
 * the whole items that fit and ends with CONTINUED, and the rest go to a continuation sheet
 * (section = the cell's index).
 */
export function fitCells(cells: string[][], heights: number[], width: number): { mode: WeeklyMode; lines: WeeklyLine[][]; continued: ContinuedItems[] } {
  const capacity = (mode: WeeklyMode, height: number) => Math.max(1, Math.floor((height - 2 * CONCERN_PAD) / mode.rowLine));
  for (const mode of MODES) {
    const lines = cells.map((items) => itemLines(items, width, mode.rowFont, true).flat());
    if (lines.every((cell, index) => cell.length <= capacity(mode, heights[index]))) return { mode, lines, continued: [] };
  }
  const mode = MODES[MODES.length - 1];
  const continued: ContinuedItems[] = [];
  const lines = cells.map((items, section) => {
    const wrapped = itemLines(items, width, mode.rowFont, true);
    const room = capacity(mode, heights[section]);
    if (wrapped.flat().length <= room) return wrapped.flat();
    const kept: WeeklyLine[] = [];
    let index = 0;
    while (index < wrapped.length && kept.length + wrapped[index].length <= room - 1) kept.push(...wrapped[index++]);
    continued.push({ section, items: wrapped.slice(index).map((_, offset) => index + offset) });
    return [...kept, { text: CONTINUED, item: -1, first: true }];
  });
  return { mode, lines, continued };
}

/** How far a point of the original page moves down: the extra of every cut at or above it. */
export function shiftAt(layout: WeeklyLayout, y: number): number {
  return layout.cuts.filter((cut) => cut.at <= y).reduce((sum, cut) => sum + cut.extra, 0);
}

/** The pieces of the page image, top to bottom: original rows from..to placed at y. */
export function imageSlices(layout: WeeklyLayout): { from: number; to: number; y: number }[] {
  const edges = [0, ...layout.cuts.map((cut) => cut.at), CONTENT_END];
  const slices = edges.slice(0, -1).map((from, index) => ({ from, to: edges[index + 1], y: from + shiftAt(layout, from) }));
  return [...slices, { from: FOOTER_TOP, to: PAGE_H, y: FOOTER_TOP }];
}
