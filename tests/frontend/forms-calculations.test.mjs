import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildMonthlyPeriods,
  calendarDaysInclusive,
  computeCpm,
  formatLongDate,
  shareByPeriod,
} from "../../src/lib/forms/schedule.ts";
import { computeTimeElapsed } from "../../src/lib/forms/monthly.ts";
import { computeSwa } from "../../src/lib/forms/swa.ts";

const close = (actual, expected, tolerance = 0.005) =>
  assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} is not within ${tolerance} of ${expected}`);

describe("calendar days (C.D.)", () => {
  it("counts both the start and the end day, like the official forms", () => {
    // SWA sample: March 28, 2025 to August 9, 2026 = 500 C.D.
    assert.equal(calendarDaysInclusive("2025-03-28", "2026-08-09"), 500);
    // PERT-CPM sample: March 28, 2025 to January 21, 2026 = 300 calendar days.
    assert.equal(calendarDaysInclusive("2025-03-28", "2026-01-21"), 300);
  });

  it("formats dates as written on the forms", () => {
    assert.equal(formatLongDate("2025-03-28"), "March 28, 2025");
    assert.equal(formatLongDate("not a date"), "");
  });
});

describe("critical path", () => {
  const activities = [
    { id: "A", duration: 5, predecessors: [] },
    { id: "B", duration: 3, predecessors: ["A"] },
    { id: "C", duration: 7, predecessors: ["A"] },
    { id: "D", duration: 2, predecessors: ["B", "C"] },
  ];

  it("computes early/late dates, float and the critical path", () => {
    const result = computeCpm(activities);
    assert.equal(result.ok, true);
    assert.equal(result.projectDuration, 14);
    assert.deepEqual(result.timings.B, { es: 5, ef: 8, ls: 9, lf: 12, totalFloat: 4, critical: false });
    assert.deepEqual(
      Object.entries(result.timings).filter(([, t]) => t.critical).map(([id]) => id).sort(),
      ["A", "C", "D"],
    );
  });

  it("rejects loops, unknown and self dependencies", () => {
    assert.match(computeCpm([{ id: "A", duration: 1, predecessors: ["B"] }, { id: "B", duration: 1, predecessors: ["A"] }]).error, /loop/);
    assert.match(computeCpm([{ id: "A", duration: 1, predecessors: ["Z"] }]).error, /unknown/);
    assert.match(computeCpm([{ id: "A", duration: 1, predecessors: ["A"] }]).error, /itself/);
    assert.match(computeCpm([{ id: "A", duration: -1, predecessors: [] }]).error, /duration/);
  });
});

describe("monthly periods", () => {
  it("joins a short first month to the next one, like the sample form", () => {
    const periods = buildMonthlyPeriods("2025-03-28", 300);
    assert.equal(periods[0].label, "March 28 - April 30, 2025");
    assert.equal(periods[1].label, "May 1 - 31, 2025");
    assert.equal(periods.at(-1).label, "January 1 - 21, 2026");
    assert.equal(periods.at(-1).endDay, 300);
  });

  it("splits an activity's days across the periods", () => {
    const periods = buildMonthlyPeriods("2026-01-01", 59); // January and February
    const shares = shareByPeriod(21, 20, periods); // Jan 22 - Feb 10
    close(shares[0], 0.5);
    close(shares[1], 0.5);
  });
});

describe("SWA formulas", () => {
  // Values from the official SWA sample (item SPL-1, total contract cost 202,299,719.83).
  const rows = [
    { kind: "group", label: "PART I. OTHER GENERAL REQUIREMENTS" },
    { kind: "item", itemNo: "SPL-1", description: "x", unit: "l.s", quantity: 1, totalContractCost: 1943976.99, previousQty: 0.54, thisPeriodQty: 0 },
    { kind: "item", itemNo: "REST", description: "x", unit: "l.s", quantity: 1, totalContractCost: 202299719.83 - 1943976.99, previousQty: 0, thisPeriodQty: 0 },
  ];

  it("matches the official sample row", () => {
    const { items } = computeSwa(rows);
    assert.equal(items[0], null);
    const item = items[1];
    close(item.weight, 0.961, 0.0005);
    close(item.percent.previous, 0.519, 0.0005);
    close(item.percent.balance, 0.442, 0.0005);
    close(item.cost.previous, 1049747.57, 0.01);
    close(item.cost.balance, 894229.42, 0.01);
  });

  it("uses the item's own unit cost for cost columns, like the sample", () => {
    // Sample SPL-14: 10 cu.m. this period = 51,661.71, which is 10 x 5,166.171 (the unit
    // cost), not 10 / 155.62 x 803,976.42 (= 51,662.80).
    const mortarBed = { kind: "item", itemNo: "SPL-14", description: "Mortar Bed", unit: "cu.m.", quantity: 155.62, unitCost: 5166.171, totalContractCost: 803976.42, previousQty: 0, thisPeriodQty: 10 };
    const { items, totals } = computeSwa([mortarBed]);
    assert.equal(items[0].qty.toDate, 10);
    close(items[0].cost.thisPeriod, 51661.71, 0.01);
    close(totals.weight, 100);
    close(totals.cost.toDate + totals.cost.balance, 803976.42, 0.01);
  });

  it("allows a cost overrun (negative balance), like the sample's Boulder Fill", () => {
    const item = { kind: "item", itemNo: "804(1)", description: "Boulder Fill", unit: "cu.m.", quantity: 81.86, unitCost: 1826.82, totalContractCost: 149539.87, previousQty: 81.86, thisPeriodQty: 0 };
    const { items } = computeSwa([item]);
    close(items[0].cost.toDate, 149543.49, 0.01);
    close(items[0].cost.balance, -3.62, 0.01);
  });
});

describe("monthly statement of time elapsed", () => {
  it("computes contract time, expiry dates, elapsed time and slippage", () => {
    const result = computeTimeElapsed({
      effectivityDate: "2025-03-28",
      originalContractDays: 500,
      extensionDays: 30,
      suspensionDays: 10,
      asOfDate: "2026-03-31",
      plannedPercent: 20,
      actualPercent: 16.6,
    });
    assert.equal(result.revisedContractDays, 530);
    assert.equal(result.originalExpiryDate, "2026-08-09"); // matches the SWA sample's completion date
    assert.equal(result.revisedExpiryDate, "2026-09-18"); // + 30 days extension + 10 days suspension
    assert.equal(result.calendarDaysElapsed, 369);
    assert.equal(result.contractTimeElapsed, 359);
    close(result.percentTimeElapsed, (359 / 530) * 100);
    close(result.slippage, -3.4);
  });
});
