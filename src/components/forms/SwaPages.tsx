"use client";

import { Fragment } from "react";
import { statusMarked } from "@/lib/forms/definitions";
import { formatMoney, formatPercent } from "@/lib/forms/format";
import type { FormProject, SwaData } from "@/lib/forms/form-data";
import { calendarDaysInclusive, formatLongDate } from "@/lib/forms/schedule";
import { computeSwa } from "@/lib/forms/swa";
import type { SwaItemResult, SwaRow, SwaTotals } from "@/lib/forms/swa";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import { FillBox, Mark, PageNumber, Placed, SignatoryName, TemplatePage, useView, Value } from "./FormView";

// Statement of Work Accomplished pages. The official top part (letterhead, project
// details, column headings) and bottom part (summary and signatures) are images of the
// official form; only the item rows between them are drawn, on the official column grid,
// because their number differs per project.

type Slice = { src: string; height: number };
type Layout = {
  width: number;
  height: number;
  top: Slice;
  continuedTop: Slice;
  bottom: Slice & { totalRow: boolean };
  rowHeight: number;
  fontSize: number;
  bottomLimit: number; // rows and the bottom part must end above this
  columns: number[]; // x of every vertical line, left to right
  unitCostColumn: boolean;
};

export const SWA_LAYOUTS: Record<"standalone" | "monthly", Layout> = {
  // The official SWA (14 x 8.5 in landscape).
  standalone: {
    width: 1008, height: 612,
    top: { src: "/forms/templates/swa-top.png", height: 266.9 },
    continuedTop: { src: "/forms/templates/swa-continued-top.png", height: 102.5 },
    bottom: { src: "/forms/templates/swa-bottom.png", height: 136, totalRow: true },
    rowHeight: 9.1, fontSize: 7.6, bottomLimit: 590,
    columns: [36, 113.4, 363.4, 392.0, 434.9, 493.3, 529.6, 567.1, 597.8, 625.3, 661.7, 697.9, 734.3, 770.5, 822.0, 864.8, 916.6, 971.5],
    unitCostColumn: false,
  },
  // Page 2 of the Monthly Progress Report (13 x 8.5 in landscape).
  monthly: {
    width: 936, height: 612,
    top: { src: "/forms/templates/monthly-swa-top.png", height: 300 },
    continuedTop: { src: "/forms/templates/monthly-swa-top.png", height: 300 },
    bottom: { src: "/forms/templates/monthly-swa-bottom.png", height: 159.8, totalRow: false },
    rowHeight: 12, fontSize: 7, bottomLimit: 555,
    columns: [42.5, 72.5, 159.5, 185.5, 226.5, 265.5, 327.5, 365.5, 407.5, 452.5, 503.5, 545.5, 587.5, 628.5, 669.5, 720.5, 778.5, 833.5, 900.5],
    unitCostColumn: true,
  },
};

type DisplayRow = { kind: "group"; itemNo: string; label: string } | { kind: "item"; row: Extract<SwaRow, { kind: "item" }>; result: SwaItemResult } | { kind: "blank" };

type Props = {
  variant: "standalone" | "monthly";
  /** Project values and the period's items and quantities. Without them the blank official form (empty rows) is shown. */
  extracted?: { project: FormProject; data: SwaData };
  /** Monthly report only: page numbers of the SWA pages. */
  pageNumbering?: { first: number; total: number };
  /** Columns and totals computed by the backend (a generated Monthly Progress Report), used
   *  instead of computing them here from the quantities. */
  computed?: { items: (SwaItemResult | null)[]; totals: SwaTotals };
};

/** Empty rows of the blank form: as many as fit on one page above the summary. */
function blankRowCount(layout: Layout): number {
  return Math.floor((layout.bottomLimit - layout.top.height - layout.bottom.height) / layout.rowHeight);
}

/** How many SWA pages the rows need (used for the Monthly report's page numbers). No rows = the blank form. */
export function swaPageCount(variant: "standalone" | "monthly", rows: SwaRow[] | undefined): number {
  const layout = SWA_LAYOUTS[variant];
  return paginate(layout, rows?.length ? rows.length : blankRowCount(layout)).length;
}

function paginate(layout: Layout, rowCount: number): { from: number; to: number; first: boolean; last: boolean }[] {
  const pages = [];
  let from = 0;
  let first = true;
  for (;;) {
    const topHeight = first ? layout.top.height : layout.continuedTop.height;
    const capacity = Math.floor((layout.bottomLimit - topHeight) / layout.rowHeight);
    const capacityWithBottom = Math.floor((layout.bottomLimit - topHeight - layout.bottom.height) / layout.rowHeight);
    const remaining = rowCount - from;
    if (remaining <= capacityWithBottom) {
      pages.push({ from, to: rowCount, first, last: true });
      return pages;
    }
    // Keep as many rows as fit above the summary for the last page, so it is not left
    // with a single row.
    const take = Math.max(1, Math.min(capacity, remaining - Math.max(capacityWithBottom, 1)));
    pages.push({ from, to: from + take, first, last: false });
    from += take;
    first = false;
  }
}

function splitGroup(label: string): { itemNo: string; label: string } {
  const match = /^(PART\s+\S+)\s+(.*)$/.exec(label);
  return match ? { itemNo: match[1], label: match[2] } : { itemNo: "", label };
}

const qty = (value: number) => new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
// Actual quantities are written without thousands separators in the narrow columns, as on
// the official sample (e.g. "1787.88").
const actualQty = (value: number) => value.toFixed(2);
const weight = (value: number) => formatPercent(value, value > 0 && value < 0.01 ? 4 : 2);

export default function SwaPages({ variant, extracted, pageNumbering, computed }: Props) {
  const layout = SWA_LAYOUTS[variant];
  const rows = extracted?.data.rows ?? [];
  const lowConfidence = extracted?.data.lowConfidence ?? {};
  const { items, totals } = computed ?? computeSwa(rows);
  const display: DisplayRow[] = rows.length
    ? rows.map((row, index) => (row.kind === "group" ? { kind: "group", ...splitGroup(row.label) } : { kind: "item", row, result: items[index] as SwaItemResult }))
    : Array.from({ length: blankRowCount(layout) }, () => ({ kind: "blank" }));
  const pages = paginate(layout, display.length);

  return (
    <>
      {pages.map((page, pageIndex) => {
        const top = page.first ? layout.top : layout.continuedTop;
        const rowsTop = top.height;
        const rowsBottom = rowsTop + (page.to - page.from) * layout.rowHeight;
        const label = pageNumbering ? `Page ${pageNumbering.first + pageIndex} of ${pageNumbering.total}` : `Statement of Work Accomplished, page ${pageIndex + 1} of ${pages.length}`;
        return (
          <TemplatePage key={pageIndex} width={layout.width} height={layout.height} label={label}>
            <SliceImage layout={layout} slice={top} y={0} />
            {extracted && (page.first || variant === "monthly") && <ProjectDetails variant={variant} project={extracted.project} period={extracted.data.period} />}
            <RowGrid layout={layout} rows={display.slice(page.from, page.to)} top={rowsTop} lowConfidence={lowConfidence} />
            {page.last && (
              <>
                <SliceImage layout={layout} slice={layout.bottom} y={rowsBottom} />
                <BottomValues layout={layout} totals={extracted ? totals : null} y={rowsBottom} />
              </>
            )}
            {pageNumbering && <PageNumber box={[760, 562.2, 864, 574.5]} text={`Page ${pageNumbering.first + pageIndex} of ${pageNumbering.total}`} />}
          </TemplatePage>
        );
      })}
    </>
  );
}

function SliceImage({ layout, slice, y }: { layout: Layout; slice: Slice; y: number }) {
  return (
    <Placed box={[0, y, layout.width, y + slice.height]}>
      {/* eslint-disable-next-line @next/next/no-img-element -- part of the official form */}
      <img className="tpl-slice" src={slice.src} alt="" draggable={false} />
    </Placed>
  );
}

function ProjectDetails({ variant, project, period }: { variant: "standalone" | "monthly"; project: FormProject; period: { start: string; end: string } }) {
  const duration = `${calendarDaysInclusive(project.startDate, project.completionDate)} C.D.`;
  const fromProject = "From the project";
  if (variant === "standalone") {
    const boxes: [number, number, number, number][] = [[239.9, 205.6, 246.8, 212.0], [317.5, 205.6, 324.0, 212.0], [395.4, 205.0, 402.0, 211.4]];
    return (
      <>
        <Value box={[176, 173, 674, 186.8]} field={project.title} title={fromProject} />
        <Value box={[176, 187.3, 674, 201.1]} field={project.location} title={fromProject} />
        <Value box={[792, 173, 934, 186.8]} field={formatLongDate(project.startDate)} title={fromProject} />
        <Value box={[792, 187.3, 934, 201.1]} field={formatLongDate(project.completionDate)} title={fromProject} />
        <Value box={[543, 201.6, 674, 215.4]} field={duration} align="center" title="Calculated" />
        <Value box={[792, 201.6, 934, 215.4]} field={periodLabel(period)} />
        {boxes.map((box, index) => <FillBox key={index} box={box} on={statusMarked(project.status, index)} />)}
      </>
    );
  }
  return (
    <>
      <Value box={[483, 125.7, 553, 139.4]} field={formatLongDate(period.end)} align="center" />
      <Value box={[152, 155.5, 559, 169.5]} field={project.projectId} title={fromProject} />
      <Value box={[152, 169.5, 559, 183.5]} field={project.title} title={fromProject} />
      <Value box={[152, 183.5, 559, 198.5]} field={project.location} title={fromProject} />
      <Value box={[152, 198.5, 559, 212.5]} field={formatMoney(project.projectCost)} title={fromProject} />
      <Value box={[732, 155.5, 898, 169.5]} field={formatLongDate(project.startDate)} title={fromProject} />
      <Value box={[732, 169.5, 898, 183.5]} field={formatLongDate(project.completionDate)} title={fromProject} />
      <Value box={[732, 183.5, 898, 198.5]} field={duration} title="Calculated" />
      <Value box={[732, 198.5, 898, 212.5]} field={project.contractor} title={fromProject} />
      <Value box={[732, 212.5, 898, 227.5]} field={project.contractId} title={fromProject} />
      {/* The printed statuses are bullets (●); the selected one is ticked to its left. */}
      {[150, 274.5, 412.5].map((x, index) => <Mark key={x} box={[x, 213.4, x + 8.5, 226.5]} field={statusMarked(project.status, index)} />)}
    </>
  );
}

function periodLabel(period: { start: string; end: string }): string {
  const start = formatLongDate(period.start);
  const end = formatLongDate(period.end);
  if (!start || !end) return "";
  const [startMonth, startDay] = start.split(" ");
  const [endMonth, endDay, endYear] = end.split(" ");
  // "March 1-31, 2026" when the period is within one month, as on the official SWA.
  return startMonth === endMonth && start.endsWith(endYear) ? `${startMonth} ${startDay.replace(",", "")}-${endDay} ${endYear}` : `${start} - ${end}`;
}

/** Cell texts of one item row, in column order. */
function cells(layout: Layout, row: Extract<SwaRow, { kind: "item" }>, result: SwaItemResult): string[] {
  const started = result.qty.toDate !== 0;
  const blank = (value: string) => (started ? value : "");
  return [
    row.itemNo,
    row.description,
    row.unit,
    qty(row.quantity),
    ...(layout.unitCostColumn ? [formatMoney(result.unitCost)] : []),
    formatMoney(row.totalContractCost),
    weight(result.weight),
    row.previousQty ? actualQty(row.previousQty) : "",
    row.thisPeriodQty ? actualQty(row.thisPeriodQty) : "",
    blank(actualQty(result.qty.toDate)),
    blank(formatPercent(result.percent.previous)),
    blank(formatPercent(result.percent.thisPeriod, 4)),
    blank(formatPercent(result.percent.toDate)),
    formatPercent(result.percent.balance),
    formatMoney(result.cost.previous),
    formatMoney(result.cost.thisPeriod),
    formatMoney(result.cost.toDate),
    formatMoney(result.cost.balance),
  ];
}

function RowGrid({ layout, rows, top, lowConfidence }: { layout: Layout; rows: DisplayRow[]; top: number; lowConfidence: Record<string, number> }) {
  const view = useView();
  const { columns, rowHeight: h, fontSize } = layout;
  const left = columns[0];
  const right = columns[columns.length - 1];
  const thisPeriodColumn = layout.unitCostColumn ? 8 : 7;
  const bottom = top + rows.length * h;

  return (
    <svg className="tpl-svg" viewBox={`0 0 ${layout.width} ${layout.height}`} aria-label="Work items">
      <g className="swa-grid">
        {rows.map((_, index) => <line key={`h-${index}`} x1={left} y1={top + (index + 1) * h} x2={right} y2={top + (index + 1) * h} />)}
        {columns.map((x, index) => <line key={`v-${index}`} x1={x} y1={top} x2={x} y2={bottom} />)}
      </g>
      {view.showData && rows.map((row, index) => {
        if (row.kind === "blank") return null;
        const y = top + index * h;
        const baseline = y + h / 2 + fontSize * 0.35;
        if (row.kind === "group") {
          return (
            <g key={index} className="swa-text swa-text--bold" fontSize={fontSize}>
              <text x={columns[0] + 2} y={baseline}>{row.itemNo}</text>
              <text x={columns[1] + 2} y={baseline}>{row.label}</text>
            </g>
          );
        }
        const texts = cells(layout, row.row, row.result);
        const confidence = lowConfidence[row.row.itemNo];
        const review = view.showReview && confidence !== undefined && confidence < REVIEW_THRESHOLD;
        return (
          <g key={index} className="swa-text" fontSize={fontSize}>
            {review && (
              <rect x={columns[thisPeriodColumn]} y={y} width={columns[thisPeriodColumn + 1] - columns[thisPeriodColumn]} height={h} className="swa-review">
                <title>{`Needs review: read with ${Math.round(confidence * 100)}% confidence`}</title>
              </rect>
            )}
            {texts.map((text, column) => {
              if (!text) return null;
              const numeric = column >= 3;
              const x = numeric ? columns[column + 1] - 2 : columns[column] + 2;
              return <text key={column} x={x} y={baseline} textAnchor={numeric ? "end" : "start"}>{text}</text>;
            })}
          </g>
        );
      })}
    </svg>
  );
}

/** Totals, summary and signatory names on the official bottom part. totals = null on the blank form. */
function BottomValues({ layout, totals, y }: { layout: Layout; totals: SwaTotals | null; y: number }) {
  const view = useView();
  const { columns } = layout;
  const last: [number, number] = [columns[columns.length - 2], columns[columns.length - 1]];
  const summary = totals ? [totals.percent.thisPeriod, totals.percent.previous, totals.percent.toDate] : [];

  if (layout.bottom.totalRow) {
    // Official SWA: TOTAL row, three summary rows, then the five signatories.
    const totalRow: [number, string][] = totals ? [
      [4, formatMoney(totals.totalContractCost)],
      [9, formatPercent(totals.percent.previous)], [10, formatPercent(totals.percent.thisPeriod)], [11, formatPercent(totals.percent.toDate)],
      [13, formatMoney(totals.cost.previous)], [14, formatMoney(totals.cost.thisPeriod)], [15, formatMoney(totals.cost.toDate)], [16, formatMoney(totals.cost.balance)],
    ] : [];
    const signatories: [number, string][] = [[36, "siteEngineer"], [220.6, "piuHead"], [388.7, "ecoDirector"], [592.4, "vpAdminFinance"], [755.9, "president"]];
    return (
      <>
        {view.showData && totalRow.map(([column, text]) => <Value key={column} box={[columns[column], y + 0.2, columns[column + 1] - 1, y + 9.3]} field={text} size={7.6} align="right" bold narrow title="Calculated" />)}
        {view.showData && summary.map((value, index) => <Value key={index} box={[last[0], y + 9.3 + index * 9.15, last[1] - 1, y + 18.4 + index * 9.15]} field={formatPercent(value)} size={7.6} align="right" bold narrow title="Calculated" />)}
        {signatories.map(([x, role]) => <SignatoryName key={role} box={[x - 1, y + 103, x + 180, y + 115.6]} role={role} size={9} />)}
      </>
    );
  }
  // Monthly report SWA page: three summary rows, then the five signatories.
  const signatories: [number, string][] = [[45, "siteEngineer"], [216, "piuHead"], [396, "ecoDirector"], [540, "vpAdminFinance"], [720, "president"]];
  return (
    <>
      {view.showData && summary.map((value, index) => <Value key={index} box={[last[0], y + 0.7 + index * 20.27, last[1] - 2, y + 20.9 + index * 20.27]} field={formatPercent(value)} size={8} align="right" bold narrow title="Calculated" />)}
      {signatories.map(([x, role]) => <Fragment key={role}><SignatoryName box={[x - 1, y + 123.3, x + 140, y + 136]} role={role} size={9} /></Fragment>)}
    </>
  );
}
