import { readFile } from "node:fs/promises";
import path from "node:path";
import type { CSSProperties, ReactNode } from "react";
import ExcelJS from "exceljs";
import ExcelWorkbook from "@/components/forms/ExcelWorkbook";
import { applyTint, readXlsxExtras, type Anchor, type Drawing, type Line, type Theme } from "@/lib/forms/xlsx-drawing";
import "@/styles/xlsx.css";

// Read-only view of an Excel (.xlsx) file kept in public/, drawn the way Excel shows it: the
// grid at Excel's own sizes (column widths, row heights, fonts in points), cell fills, borders,
// merged cells, text that spills into empty neighbours, the sheet's pictures and shapes
// (CPM network nodes, arrows, text boxes), column letters and row numbers, sheet tabs and
// the sheet's saved zoom. The file is read on the server for each request, so replacing it
// updates the page without a rebuild. ExcelFileView shows a workbook from its bytes (e.g. a
// project's uploaded PERT-CPM).

type Props = {
  /** Path of the file inside public/, e.g. "forms/templates/PERT-CPM.xlsx". */
  file: string;
  title: string;
};

type Box = { left: number; top: number; width: number; height: number };
type Fill = Box & { color: string };
type Text = Box & { content: ReactNode; style: CSSProperties; wrap: boolean };
type Segment = { x1: number; y1: number; x2: number; y2: number; style: string; color: string };
type Sheet = {
  name: string;
  zoom: number;
  gridlines: boolean;
  width: number;
  height: number;
  cols: { label: string; left: number; width: number }[];
  rows: { label: number; top: number; height: number }[];
  fills: Fill[];
  texts: Text[];
  borders: Segment[];
  drawings: Drawing[];
  colX: (index: number) => number;
  rowY: (index: number) => number;
};

const DEFAULT_FONT: Partial<ExcelJS.Font> = { name: "Calibri", size: 11 };
/** Excel's default palette for indexed colors (64: system foreground, 65: system background). */
const INDEXED = ("000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF 000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF "
  + "800000 008000 000080 808000 800080 008080 C0C0C0 808080 9999FF 993366 FFFFCC CCFFFF 660066 FF8080 0066CC CCCCFF "
  + "000080 FF00FF FFFF00 00FFFF 800080 800000 008080 0000FF 00CCFF CCFFFF CCFFCC FFFF99 99CCFF FF99CC CC99FF FFCC99 "
  + "3366FF 33CCCC 99CC00 FFCC00 FF9900 FF6600 666699 969696 003366 339966 003300 333300 993300 993366 333399 333333 000000 FFFFFF").split(" ");
/** Cell theme color indexes 0–11, in the order Excel numbers them. */
const THEME_ORDER = ["lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"];
/** Stroke width (px) and dash pattern of each Excel border style. */
const BORDER_STYLES: Record<string, { width: number; dash?: string; rank: number }> = {
  hair: { width: 1, dash: "1 1", rank: 1 }, dotted: { width: 1, dash: "2 2", rank: 2 }, dashDotDot: { width: 1, dash: "6 2 2 2 2 2", rank: 3 },
  dashDot: { width: 1, dash: "6 2 2 2", rank: 4 }, dashed: { width: 1, dash: "3 1", rank: 5 }, thin: { width: 1, rank: 6 },
  mediumDashDotDot: { width: 2, dash: "8 2 3 2 3 2", rank: 7 }, slantDashDot: { width: 2, dash: "10 2 4 2", rank: 8 },
  mediumDashDot: { width: 2, dash: "8 2 3 2", rank: 9 }, mediumDashed: { width: 2, dash: "8 2", rank: 10 }, medium: { width: 2, rank: 11 },
  double: { width: 3, rank: 12 }, thick: { width: 3, rank: 13 },
};
/** DrawingML dash presets, in multiples of the line width. */
const LINE_DASHES: Record<string, number[]> = {
  dash: [4, 3], sysDash: [3, 1], sysDot: [1, 1], dot: [1, 3], lgDash: [8, 3], dashDot: [4, 3, 1, 3],
  lgDashDot: [8, 3, 1, 3], lgDashDotDot: [8, 3, 1, 3, 1, 3], sysDashDot: [3, 1, 1, 1], sysDashDotDot: [3, 1, 1, 1, 1, 1],
};

export default async function ExcelSheetView({ file, title }: Props) {
  let buffer: Buffer;
  try {
    buffer = await readFile(path.join(process.cwd(), "public", file));
  } catch {
    return (
      <section className="xlsx-view">
        <h2>{title}</h2>
        <p className="xlsx-note">No Excel file yet. Add it as public/{file}.</p>
      </section>
    );
  }

  return (
    <section className="xlsx-view">
      <h2>{title}</h2>
      <p className="xlsx-note"><a href={`/${file}`} download>Download the Excel file</a></p>
      <ExcelFileView data={buffer} />
    </section>
  );
}

/** The workbook in `data` (the bytes of an .xlsx file) in the Excel window; a note if it cannot be read. */
export async function ExcelFileView({ data, initialSheet }: { data: Buffer; initialSheet?: string }) {
  let sheets: Sheet[];
  try {
    sheets = await loadSheets(data);
  } catch (error) {
    console.error("Excel file could not be read:", error instanceof Error ? error.message : "unknown error");
    return <p className="xlsx-error">This Excel file could not be opened in the browser. Download it to view it in Excel.</p>;
  }
  if (sheets.length === 0) return <p className="xlsx-error">This Excel file has no visible sheets.</p>;
  return <ExcelWorkbook initialSheet={initialSheet} sheets={sheets.map((sheet, index) => ({ name: sheet.name, zoom: sheet.zoom, width: sheet.width, content: <SheetGrid sheet={sheet} id={`xs${index}`} /> }))} />;
}

function SheetGrid({ sheet, id }: { sheet: Sheet; id: string }) {
  const headWidth = Math.max(26, 10 + String(sheet.rows.at(-1)?.label ?? 1).length * 8);
  return (
    <div className="xlsx-sheet" style={{ gridTemplateColumns: `${headWidth}px ${sheet.width}px`, gridTemplateRows: `20px ${sheet.height}px` }}>
      <div className="xlsx-corner" aria-hidden />
      <div className="xlsx-colbar" aria-hidden>
        {sheet.cols.map((col) => col.width > 0 && <span key={col.label} style={{ left: col.left, width: col.width }}>{col.label}</span>)}
      </div>
      <div className="xlsx-rowbar" aria-hidden>
        {sheet.rows.map((row) => row.height > 0 && <span key={row.label} style={{ top: row.top, height: row.height }}>{row.label}</span>)}
      </div>
      <div className="xlsx-cells">
        <svg className="xlsx-layer" width={sheet.width} height={sheet.height} shapeRendering="crispEdges" aria-hidden>
          {sheet.gridlines && <path d={gridPath(sheet)} stroke="#d4d4d4" strokeWidth={1} fill="none" />}
          {sheet.fills.map((fill, i) => <rect key={i} x={fill.left} y={fill.top} width={fill.width} height={fill.height} fill={fill.color} />)}
        </svg>
        {sheet.texts.map((text, i) => (
          <div key={i} className={text.wrap ? "xlsx-text wrap" : "xlsx-text"} style={{ left: text.left, top: text.top, width: text.width, height: text.height, ...text.style }}>
            <span>{text.content}</span>
          </div>
        ))}
        <svg className="xlsx-layer" width={sheet.width} height={sheet.height} aria-hidden>
          {sheet.borders.map((segment, i) => <BorderLine key={i} segment={segment} />)}
        </svg>
        <Drawings sheet={sheet} id={id} />
      </div>
    </div>
  );
}

function gridPath(sheet: Sheet): string {
  const vertical = sheet.cols.map((col) => `M${col.left + col.width - 0.5} 0V${sheet.height}`);
  const horizontal = sheet.rows.map((row) => `M0 ${row.top + row.height - 0.5}H${sheet.width}`);
  return vertical.join("") + horizontal.join("");
}

function BorderLine({ segment }: { segment: Segment }) {
  const style = BORDER_STYLES[segment.style] ?? BORDER_STYLES.thin;
  const { x1, y1, x2, y2, color } = segment;
  // Odd widths sit on the pixel row/column just before the boundary, like the gridlines.
  const shift = style.width % 2 ? -0.5 : 0;
  const vertical = x1 === x2;
  const line = (offset: number, width: number, key?: number) => (
    <line key={key} x1={x1 + (vertical ? shift + offset : 0)} y1={y1 + (vertical ? 0 : shift + offset)} x2={x2 + (vertical ? shift + offset : 0)} y2={y2 + (vertical ? 0 : shift + offset)}
      stroke={color} strokeWidth={width} strokeDasharray={style.dash} strokeLinecap={style.dash ? "butt" : "square"} shapeRendering="crispEdges" />
  );
  return segment.style === "double" ? <>{line(-1, 1, 0)}{line(1, 1, 1)}</> : line(0, style.width);
}

function Drawings({ sheet, id }: { sheet: Sheet; id: string }) {
  if (sheet.drawings.length === 0) return null;
  const markers = new Map<string, { type: string; color: string; size: number }>();
  const markerId = (end: Line["tail"], color: string) => {
    if (!end) return undefined;
    const key = `${id}-${end.type}-${end.size}-${color.slice(1)}`;
    markers.set(key, { type: end.type, color, size: end.size });
    return `url(#${key})`;
  };
  const items = sheet.drawings.map((drawing, i) => {
    const box = drawingBox(drawing, sheet);
    if (box.width <= 0 && box.height <= 0 && drawing.kind === "picture") return null;
    const { left: x, top: y, width: w, height: h } = box;
    const flip = `translate(${x + (drawing.flipH ? w : 0)} ${y + (drawing.flipV ? h : 0)}) scale(${drawing.flipH ? -1 : 1} ${drawing.flipV ? -1 : 1})`;
    const rotate = drawing.rotation ? `rotate(${drawing.rotation} ${x + w / 2} ${y + h / 2})` : undefined;
    const line = drawing.line;
    const paint = {
      fill: drawing.fill ?? "none",
      stroke: line?.color ?? "none",
      strokeWidth: line?.width,
      strokeDasharray: line?.dash && LINE_DASHES[line.dash] ? LINE_DASHES[line.dash].map((v) => v * line.width).join(" ") : undefined,
    };
    const ends = line ? { markerStart: markerId(line.head, line.color), markerEnd: markerId(line.tail, line.color) } : {};
    return (
      <g key={i} transform={rotate}>
        <g transform={flip}>
          {drawing.kind === "picture"
            ? <><image href={drawing.image} width={w} height={h} preserveAspectRatio="none" />{line && <rect width={w} height={h} fill="none" stroke={line.color} strokeWidth={line.width} />}</>
            : <Geometry drawing={drawing} width={w} height={h} paint={paint} ends={ends} />}
        </g>
        {drawing.text && <ShapeTextBox text={drawing.text} box={box} />}
      </g>
    );
  });
  return (
    <svg className="xlsx-layer" width={sheet.width} height={sheet.height} overflow="visible" aria-hidden>
      <defs>
        {[...markers].map(([key, marker]) => (
          <marker key={key} id={key} viewBox="0 0 10 10" refX={9} refY={5} markerUnits="strokeWidth" markerWidth={marker.size} markerHeight={marker.size} orient="auto-start-reverse" overflow="visible">
            {marker.type === "arrow"
              ? <path d="M1 1L9 5L1 9" fill="none" stroke={marker.color} strokeWidth={10 / marker.size} strokeLinejoin="miter" />
              : marker.type === "oval"
                ? <circle cx={5} cy={5} r={5} fill={marker.color} />
                : marker.type === "diamond"
                  ? <path d="M5 0L10 5L5 10L0 5Z" fill={marker.color} />
                  : <path d={marker.type === "stealth" ? "M0 0L10 5L0 10L3 5Z" : "M0 0L10 5L0 10Z"} fill={marker.color} />}
          </marker>
        ))}
      </defs>
      {items}
    </svg>
  );
}

type Paint = { fill: string; stroke: string; strokeWidth?: number; strokeDasharray?: string };

function Geometry({ drawing, width: w, height: h, paint, ends }: { drawing: Drawing; width: number; height: number; paint: Paint; ends: { markerStart?: string; markerEnd?: string } }) {
  const open = { ...paint, fill: "none", ...ends };
  switch (drawing.geometry) {
    case "custom":
      return drawing.paths?.map((p, i) => (
        <path key={i} d={p.d} transform={`scale(${w / p.w} ${h / p.h})`} vectorEffect="non-scaling-stroke"
          fill={p.fill ? paint.fill : "none"} stroke={p.stroke ? paint.stroke : "none"} strokeWidth={paint.strokeWidth} strokeDasharray={paint.strokeDasharray} />
      ));
    case "ellipse":
      return <ellipse cx={w / 2} cy={h / 2} rx={w / 2} ry={h / 2} {...paint} />;
    case "roundRect":
      return <rect width={w} height={h} rx={Math.min(w, h) / 6} {...paint} />;
    case "line":
    case "straightConnector1":
      return <line x1={0} y1={0} x2={w} y2={h} {...open} />;
    case "bentConnector2":
      return <path d={`M0 0H${w}V${h}`} {...open} />;
    case "bentConnector3":
      return <path d={`M0 0H${w / 2}V${h}H${w}`} {...open} />;
    case "curvedConnector3":
      return <path d={`M0 0C${w / 2} 0 ${w / 2} ${h} ${w} ${h}`} {...open} />;
    case "triangle":
      return <path d={`M${w / 2} 0L${w} ${h}H0Z`} {...paint} />;
    case "rtTriangle":
      return <path d={`M0 0V${h}H${w}Z`} {...paint} />;
    case "diamond":
      return <path d={`M${w / 2} 0L${w} ${h / 2}L${w / 2} ${h}L0 ${h / 2}Z`} {...paint} />;
    default:
      return <rect width={w} height={h} {...paint} />;
  }
}

function ShapeTextBox({ text, box }: { text: NonNullable<Drawing["text"]>; box: Box }) {
  const [top, right, bottom, left] = text.insets;
  return (
    <foreignObject x={box.left} y={box.top} width={Math.max(box.width, 1)} height={Math.max(box.height, 1)} overflow="visible">
      <div className="xlsx-shape-text" style={{
        justifyContent: text.anchor === "middle" ? "center" : text.anchor === "bottom" ? "flex-end" : "flex-start",
        overflow: text.clip ? "hidden" : "visible",
        padding: `${top}px ${right}px ${bottom}px ${left}px`,
        whiteSpace: text.wrap ? "pre-wrap" : "pre",
      }}>
        {text.paragraphs.map((p, i) => (
          <p key={i} style={{ fontSize: `${p.size}pt`, textAlign: p.align }}>
            {p.runs.length === 0 ? " " : p.runs.map((run, j) => (
              <span key={j} style={{ color: run.color, fontSize: `${run.size}pt`, fontStyle: run.italic ? "italic" : undefined, fontWeight: run.bold ? 700 : undefined, textDecoration: run.underline ? "underline" : undefined }}>{run.text}</span>
            ))}
          </p>
        ))}
      </div>
    </foreignObject>
  );
}

function drawingBox(drawing: Drawing, sheet: Sheet): Box {
  const point = (anchor: Anchor) => ({ x: sheet.colX(anchor.col) + anchor.colOff, y: sheet.rowY(anchor.row) + anchor.rowOff });
  const from = point(drawing.from);
  const to = drawing.to ? point(drawing.to) : { x: from.x + (drawing.size?.width ?? 0), y: from.y + (drawing.size?.height ?? 0) };
  return { left: from.x, top: from.y, width: to.x - from.x, height: to.y - from.y };
}

async function loadSheets(buffer: Buffer): Promise<Sheet[]> {
  const workbook = new ExcelJS.Workbook();
  // exceljs declares its own Buffer type.
  await workbook.xlsx.load(buffer as unknown as ExcelJS.Buffer);
  const extras = await readXlsxExtras(buffer);
  return workbook.worksheets
    .filter((ws) => ws.state === "visible" && (ws.actualRowCount > 0 || extras.drawings.get(ws.name)?.length))
    .map((ws) => toSheet(ws, extras.theme, extras.drawings.get(ws.name) ?? []));
}

function toSheet(ws: ExcelJS.Worksheet, theme: Theme, drawings: Drawing[]): Sheet {
  // The grid reaches the last used row/column, or further if a drawing does.
  const rowCount = Math.max(ws.rowCount, ...drawings.map((d) => (d.to ?? d.from).row + 1));
  const colCount = Math.max(ws.columnCount, ...drawings.map((d) => (d.to ?? d.from).col + 1));
  const defaultWidth = ws.properties.defaultColWidth ?? 8.43;
  const defaultHeight = ws.properties.defaultRowHeight ?? 15;
  // Excel sizes: column widths in characters of the default font (7px each), row heights in points.
  const colWidths = Array.from({ length: colCount }, (_, i) => {
    const column = ws.getColumn(i + 1);
    return column.hidden ? 0 : Math.round((column.width ?? defaultWidth) * 7);
  });
  const rowHeights = Array.from({ length: rowCount }, (_, i) => {
    const row = ws.getRow(i + 1);
    return row.hidden ? 0 : Math.round((row.height ?? defaultHeight) * 4 / 3);
  });
  const colStarts = cumulative(colWidths);
  const rowStarts = cumulative(rowHeights);
  // 0-based column/row index → px; past the grid, default sizes continue.
  const colX = (i: number) => i <= colCount ? colStarts[i] : colStarts[colCount] + (i - colCount) * Math.round(defaultWidth * 7);
  const rowY = (i: number) => i <= rowCount ? rowStarts[i] : rowStarts[rowCount] + (i - rowCount) * Math.round(defaultHeight * 4 / 3);

  // Merged ranges: id of the range each cell belongs to; the top-left cell holds value and style.
  const merges: { r0: number; c0: number; r1: number; c1: number }[] = [];
  const mergeOf = new Map<string, number>();
  for (const range of (ws.model as { merges?: string[] }).merges ?? []) {
    const [from, to] = range.split(":").map((ref) => ws.getCell(ref));
    const merge = { r0: Number(from.row), c0: Number(from.col), r1: Number(to.row), c1: Number(to.col) };
    for (let r = merge.r0; r <= merge.r1; r++) for (let c = merge.c0; c <= merge.c1; c++) mergeOf.set(`${r},${c}`, merges.length);
    merges.push(merge);
  }
  const isMaster = (r: number, c: number) => {
    const m = mergeOf.get(`${r},${c}`);
    return m !== undefined && merges[m].r0 === r && merges[m].c0 === c;
  };
  const isCovered = (r: number, c: number) => mergeOf.has(`${r},${c}`) && !isMaster(r, c);

  const cells: ExcelJS.Cell[][] = [];
  const texts: string[][] = [];
  for (let r = 1; r <= rowCount; r++) {
    cells[r] = [];
    texts[r] = [];
    const row = ws.getRow(r);
    for (let c = 1; c <= colCount; c++) {
      const cell = row.getCell(c);
      cells[r][c] = cell;
      texts[r][c] = isCovered(r, c) ? "" : cellText(cell);
    }
  }
  const boxOf = (r0: number, c0: number, r1: number, c1: number): Box => ({ left: colX(c0 - 1), top: rowY(r0 - 1), width: colX(c1) - colX(c0 - 1), height: rowY(r1) - rowY(r0 - 1) });

  // Fills: merged ranges as one box (white when unfilled, as Excel hides gridlines inside them),
  // other cells as runs of the same color along a row.
  const fills: Fill[] = [];
  for (const merge of merges) {
    fills.push({ ...boxOf(merge.r0, merge.c0, merge.r1, merge.c1), color: fillColor(cells[merge.r0]?.[merge.c0], theme) ?? "#ffffff" });
  }
  for (let r = 1; r <= rowCount; r++) {
    if (!rowHeights[r - 1]) continue;
    for (let c = 1; c <= colCount; c++) {
      if (mergeOf.has(`${r},${c}`)) continue;
      const color = fillColor(cells[r][c], theme);
      if (!color) continue;
      let end = c;
      while (end < colCount && !mergeOf.has(`${r},${end + 1}`) && fillColor(cells[r][end + 1], theme) === color) end++;
      fills.push({ ...boxOf(r, c, r, end), color });
      c = end;
    }
  }

  // Text: merged cells keep to their range; other text that does not wrap spills into empty
  // neighbours (rightwards when left-aligned, leftwards when right-aligned, both when centred).
  const isEmpty = (r: number, c: number) => c >= 1 && c <= colCount && !mergeOf.has(`${r},${c}`) && texts[r][c] === "";
  const textItems: Text[] = [];
  for (let r = 1; r <= rowCount; r++) {
    if (!rowHeights[r - 1]) continue;
    for (let c = 1; c <= colCount; c++) {
      const text = texts[r][c];
      if (!text || !colWidths[c - 1]) continue;
      const cell = cells[r][c];
      const value = valueOf(cell);
      const merge = isMaster(r, c) ? merges[mergeOf.get(`${r},${c}`)!] : undefined;
      const horizontal = horizontalAlign(cell, value);
      const wrap = !!cell.alignment?.wrapText;
      let box = merge ? boxOf(merge.r0, merge.c0, merge.r1, merge.c1) : boxOf(r, c, r, c);
      if (!merge && !wrap && (typeof value === "string" || isTextObject(value))) {
        let right = c;
        let left = c;
        if (horizontal !== "right") while (isEmpty(r, right + 1)) right++;
        if (horizontal !== "left") while (isEmpty(r, left - 1)) left--;
        if (horizontal === "center") {
          const reach = Math.min(colX(right) - colX(c), colX(c - 1) - colX(left - 1));
          box = { ...box, left: box.left - reach, width: box.width + 2 * reach };
        } else box = boxOf(r, left, r, right);
      }
      const indent = (cell.alignment?.indent ?? 0) * 9;
      textItems.push({
        ...box,
        wrap,
        content: richContent(cell, theme) ?? text,
        style: {
          ...fontStyle(cell.font, theme),
          alignItems: cell.alignment?.vertical === "top" ? "flex-start" : cell.alignment?.vertical === "middle" ? "center" : "flex-end",
          justifyContent: horizontal === "center" ? "center" : horizontal === "right" ? "flex-end" : "flex-start",
          textAlign: horizontal,
          paddingLeft: indent && horizontal === "left" ? 3 + indent : undefined,
          paddingRight: indent && horizontal === "right" ? 3 + indent : undefined,
        },
      });
    }
  }

  return {
    name: ws.name,
    zoom: ws.views[0]?.zoomScale ?? 100,
    gridlines: ws.views[0]?.showGridLines !== false,
    width: colX(colCount),
    height: rowY(rowCount),
    cols: colWidths.map((width, i) => ({ label: ws.getColumn(i + 1).letter, left: colStarts[i], width })),
    rows: rowHeights.map((height, i) => ({ label: i + 1, top: rowStarts[i], height })),
    fills,
    texts: textItems,
    borders: borderSegments(cells, rowCount, colCount, mergeOf, colX, rowY, theme),
    drawings,
    colX,
    rowY,
  };
}

/** Cell borders as lines; where two cells share an edge the heavier border wins. Runs along a line are joined. */
function borderSegments(cells: ExcelJS.Cell[][], rowCount: number, colCount: number, mergeOf: Map<string, number>, colX: (i: number) => number, rowY: (i: number) => number, theme: Theme): Segment[] {
  const sideOf = (r: number, c: number, side: "left" | "right" | "top" | "bottom") => {
    const border = r >= 1 && r <= rowCount && c >= 1 && c <= colCount ? cells[r][c].border?.[side] : undefined;
    return border?.style ? { style: border.style as string, color: color(border.color, theme) ?? "#000000" } : undefined;
  };
  const heavier = (a?: { style: string; color: string }, b?: { style: string; color: string }) =>
    !a ? b : !b ? a : (BORDER_STYLES[b.style]?.rank ?? 0) > (BORDER_STYLES[a.style]?.rank ?? 0) ? b : a;
  const sameMerge = (r1: number, c1: number, r2: number, c2: number) => {
    const m = mergeOf.get(`${r1},${c1}`);
    return m !== undefined && m === mergeOf.get(`${r2},${c2}`);
  };
  const segments: Segment[] = [];
  const run = (count: number, edgeAt: (i: number) => { style: string; color: string } | undefined, emit: (from: number, to: number, edge: { style: string; color: string }) => void) => {
    for (let i = 1; i <= count; i++) {
      const edge = edgeAt(i);
      if (!edge) continue;
      let end = i;
      while (end < count && edgeAt(end + 1)?.style === edge.style && edgeAt(end + 1)?.color === edge.color) end++;
      emit(i, end, edge);
      i = end;
    }
  };
  // Vertical lines at the left edge of column c + 1 (c = 0 is the sheet's left edge).
  for (let c = 0; c <= colCount; c++) {
    const x = colX(c);
    run(rowCount, (r) => (sameMerge(r, c, r, c + 1) ? undefined : heavier(sideOf(r, c, "right"), sideOf(r, c + 1, "left"))),
      (from, to, edge) => segments.push({ x1: x, y1: rowY(from - 1), x2: x, y2: rowY(to), ...edge }));
  }
  // Horizontal lines at the top edge of row r + 1.
  for (let r = 0; r <= rowCount; r++) {
    const y = rowY(r);
    run(colCount, (c) => (sameMerge(r, c, r + 1, c) ? undefined : heavier(sideOf(r, c, "bottom"), sideOf(r + 1, c, "top"))),
      (from, to, edge) => segments.push({ x1: colX(from - 1), y1: y, x2: colX(to), y2: y, ...edge }));
  }
  return segments.filter((s) => s.x1 !== s.x2 || s.y1 !== s.y2);
}

function cumulative(sizes: number[]): number[] {
  const starts = [0];
  for (const size of sizes) starts.push(starts[starts.length - 1] + size);
  return starts;
}

function horizontalAlign(cell: ExcelJS.Cell, value: unknown): "left" | "center" | "right" | "justify" {
  const horizontal = cell.alignment?.horizontal;
  if (horizontal === "center" || horizontal === "centerContinuous") return "center";
  if (horizontal === "right") return "right";
  if (horizontal === "left" || horizontal === "fill") return "left";
  if (horizontal === "justify" || horizontal === "distributed") return "justify";
  // General: numbers and dates right, booleans and errors centred, text left.
  if (typeof value === "number" || value instanceof Date) return "right";
  if (typeof value === "boolean" || (value && typeof value === "object" && "error" in value)) return "center";
  return "left";
}

function fontStyle(font: Partial<ExcelJS.Font> | undefined, theme: Theme): CSSProperties {
  const f = { ...DEFAULT_FONT, ...font };
  const decorations = [f.underline && f.underline !== "none" ? "underline" : "", f.strike ? "line-through" : ""].filter(Boolean).join(" ");
  return {
    color: color(f.color, theme),
    fontFamily: f.name === "Calibri" ? "Calibri, Carlito, sans-serif" : `"${f.name}", Calibri, Carlito, sans-serif`,
    fontSize: `${f.size}pt`,
    fontStyle: f.italic ? "italic" : undefined,
    fontWeight: f.bold ? 700 : undefined,
    textDecoration: decorations || undefined,
  };
}

/** Rich text as spans in their own fonts; null for plain values. */
function richContent(cell: ExcelJS.Cell, theme: Theme): ReactNode {
  const value = valueOf(cell);
  if (!value || typeof value !== "object" || !("richText" in value)) return null;
  return (value as ExcelJS.CellRichTextValue).richText.map((part, i) => (
    <span key={i} style={part.font ? fontStyle({ ...cell.font, ...part.font }, theme) : undefined}>{part.text}</span>
  ));
}

function fillColor(cell: ExcelJS.Cell | undefined, theme: Theme): string | undefined {
  const fill = cell?.fill;
  if (fill?.type !== "pattern" || fill.pattern === "none") return undefined;
  return color(fill.pattern === "solid" ? fill.fgColor : fill.bgColor ?? fill.fgColor, theme);
}

function color(value: Partial<ExcelJS.Color> & { indexed?: number; tint?: number } | undefined, theme: Theme): string | undefined {
  if (!value) return undefined;
  if (value.argb && value.argb.length === 8) return applyTint(`#${value.argb.slice(2).toLowerCase()}`, value.tint);
  if (value.theme !== undefined) {
    const hex = theme[THEME_ORDER[value.theme]];
    return hex ? applyTint(hex, value.tint) : undefined;
  }
  if (value.indexed !== undefined && INDEXED[value.indexed]) return `#${INDEXED[value.indexed].toLowerCase()}`;
  return undefined;
}

function isTextObject(value: unknown): boolean {
  return !!value && typeof value === "object" && ("richText" in value || "text" in value);
}

/** The cell's value, with formulas replaced by their result. */
function valueOf(cell: ExcelJS.Cell): unknown {
  const value = cell.value;
  if (value && typeof value === "object" && "formula" in value) return value.result;
  if (value && typeof value === "object" && "sharedFormula" in value) return value.result;
  return value;
}

function cellText(cell: ExcelJS.Cell): string {
  const value = valueOf(cell);
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return formatNumber(value, cell.numFmt);
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  if (value instanceof Date) return value.toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" });
  if (typeof value === "object") {
    if ("richText" in value) return (value as ExcelJS.CellRichTextValue).richText.map((part) => part.text).join("");
    if ("text" in value) return String((value as ExcelJS.CellHyperlinkValue).text);
    if ("error" in value) return String((value as ExcelJS.CellErrorValue).error);
    return "";
  }
  return String(value);
}

/** Number shown as Excel's format would (decimals, thousands separator, percent, negatives in brackets); General shows up to 10 digits. */
function formatNumber(value: number, numFmt?: string): string {
  const [positive = "General", negative, zero] = (numFmt ?? "General").split(";");
  if (value === 0 && zero?.includes('"-"')) return "-";
  const useNegative = value < 0 && !!negative;
  const format = useNegative ? negative : positive;
  const shown = useNegative ? Math.abs(value) : value;
  const decimals = format.match(/\.(0+)/)?.[1].length;
  let text: string;
  if (format.includes("%")) text = `${(shown * 100).toFixed(decimals ?? 0)}%`;
  else if (decimals === undefined && !format.includes("0")) text = String(Number(shown.toPrecision(10)));
  else text = shown.toLocaleString("en-US", { minimumFractionDigits: decimals ?? 0, maximumFractionDigits: decimals ?? 0, useGrouping: format.includes(",") });
  return useNegative && format.includes("(") ? `(${text})` : text;
}
