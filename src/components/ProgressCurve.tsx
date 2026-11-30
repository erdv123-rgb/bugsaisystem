"use client";

import { useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { curveGeometry, formatPercent, nearestIndex } from "@/lib/progress";
import type { CurvePoint } from "@/lib/progress";
import { formatProjectDate } from "@/lib/project-home";

// Plot size in SVG units (the SVG scales to the card width).
const WIDTH = 640;
const HEIGHT = 220;
const PAD = { top: 12, right: 72, bottom: 28, left: 40 };
const PLOT_W = WIDTH - PAD.left - PAD.right;
const PLOT_H = HEIGHT - PAD.top - PAD.bottom;
const GRID = [0, 25, 50, 75, 100];

type Props = { points: CurvePoint[]; asOf: string };

// S-curve: cumulative planned % vs. actual % per day (computed by the backend). Two series:
// a legend plus a label at each line's end, so identity never rests on color alone; a
// crosshair tooltip (pointer or arrow keys) reads both values for a day. The activity table
// on the same card is the table view.
export default function ProgressCurve({ points, asOf }: Props) {
  const geometry = curveGeometry(points, PLOT_W, PLOT_H, asOf);
  const [active, setActive] = useState<number | null>(null);
  if (points.length === 0) return null;
  const y = (percent: number) => PAD.top + PLOT_H - (percent / 100) * PLOT_H;
  const last = points[points.length - 1];
  const lastActual = geometry.lastActual >= 0 ? points[geometry.lastActual] : null;
  const point = active !== null ? points[active] : null;

  const onPointer = (event: PointerEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - box.left) / box.width) * PLOT_W;
    setActive(nearestIndex(geometry.xs, x));
  };
  const onKey = (event: KeyboardEvent<SVGSVGElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const start = active ?? (geometry.asOf >= 0 ? geometry.asOf : points.length - 1);
    setActive(Math.min(Math.max(start + (event.key === "ArrowRight" ? 1 : -1), 0), points.length - 1));
  };

  return (
    <figure className="pg-curve">
      <figcaption>
        <span className="pg-legend"><i className="pg-key pg-key-planned" aria-hidden="true" /> Planned (cumulative)</span>
        <span className="pg-legend"><i className="pg-key pg-key-actual" aria-hidden="true" /> Actual (SWA)</span>
        <span className="pg-legend"><i className="pg-key-dot" aria-hidden="true" /> A verified logbook (site record)</span>
      </figcaption>
      <div className="pg-curve-box">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="img"
          aria-label={`S-curve from ${formatProjectDate(points[0].day)} to ${formatProjectDate(last.day)}: planned ${formatPercent(points[geometry.asOf]?.planned ?? null)} and actual ${formatPercent(lastActual?.actual ?? null)} as of the as-of date (from the latest SWA). Use the left and right arrow keys to read each day.`}
          tabIndex={0}
          onKeyDown={onKey}
          onBlur={() => setActive(null)}
        >
          {GRID.map((percent) => (
            <g key={percent}>
              <line className="pg-grid" x1={PAD.left} x2={PAD.left + PLOT_W} y1={y(percent)} y2={y(percent)} />
              <text className="pg-axis" x={PAD.left - 6} y={y(percent) + 4} textAnchor="end">{percent}%</text>
            </g>
          ))}
          <text className="pg-axis" x={PAD.left} y={HEIGHT - 8}>{formatProjectDate(points[0].day)}</text>
          <text className="pg-axis" x={PAD.left + PLOT_W} y={HEIGHT - 8} textAnchor="end">{formatProjectDate(last.day)}</text>
          <g transform={`translate(${PAD.left} ${PAD.top})`}>
            {geometry.asOf >= 0 && <line className="pg-today" x1={geometry.xs[geometry.asOf]} x2={geometry.xs[geometry.asOf]} y1={0} y2={PLOT_H} />}
            <polyline className="pg-line-planned" points={geometry.planned} />
            {geometry.actual && <polyline className="pg-line-actual" points={geometry.actual} />}
            {geometry.logbooks.map(([cx, cy]) => <circle key={`${cx}-${cy}`} className="pg-logbook" cx={cx} cy={cy} r={2.5} />)}
            {active !== null && <line className="pg-crosshair" x1={geometry.xs[active]} x2={geometry.xs[active]} y1={0} y2={PLOT_H} />}
            {point && <circle className="pg-dot pg-dot-planned" cx={geometry.xs[active!]} cy={PLOT_H - (point.planned / 100) * PLOT_H} r={4} />}
            {point && point.actual !== null && <circle className="pg-dot pg-dot-actual" cx={geometry.xs[active!]} cy={PLOT_H - (point.actual / 100) * PLOT_H} r={4} />}
            <rect className="pg-hit" x={0} y={0} width={PLOT_W} height={PLOT_H} onPointerMove={onPointer} onPointerLeave={() => setActive(null)} />
          </g>
          {/* Direct labels at the line ends (text in ink; the line key carries the color). */}
          <text className="pg-end-label" x={PAD.left + PLOT_W + 6} y={y(last.planned) + 4}>Planned</text>
          {lastActual && (
            <text className="pg-end-label" x={PAD.left + geometry.xs[geometry.lastActual] + 6} y={y(lastActual.actual ?? 0) + (Math.abs((lastActual.actual ?? 0) - lastActual.planned) < 6 ? 14 : 4)}>
              Actual {formatPercent(lastActual.actual)}
            </text>
          )}
        </svg>
        {point && (
          <div className="pg-tooltip" role="status" style={{ left: `${((PAD.left + geometry.xs[active!]) / WIDTH) * 100}%` }}>
            <strong>{formatProjectDate(point.day)}</strong>
            <span><i className="pg-key pg-key-planned" aria-hidden="true" /> <b>{formatPercent(point.planned)}</b> planned</span>
            <span><i className="pg-key pg-key-actual" aria-hidden="true" /> <b>{point.actual === null ? "no SWA yet" : formatPercent(point.actual)}</b>{point.actual === null ? "" : point.logbook ? " actual (SWA; verified logbook this day)" : " actual (SWA)"}</span>
          </div>
        )}
      </div>
    </figure>
  );
}
