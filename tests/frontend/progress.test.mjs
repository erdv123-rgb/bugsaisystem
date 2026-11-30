import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  canRecordProgress,
  curveGeometry,
  formatPercent,
  formatSigned,
  hasSwaActual,
  logbookLinksUrl,
  logbookLinkUrl,
  MATCH_LINES_ANCHOR,
  matchLinesPath,
  nearestIndex,
  NO_SWA_YET,
  parseProjectProgress,
  plannedOnly,
  PROGRESS_STATUS_LABELS,
  statusRule,
  WEIGHTING_LABELS,
} from "../../src/lib/progress.ts";
import { manilaDate, manilaToday, PROJECT_TIME_ZONE } from "../../src/lib/local-date.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const LOGBOOK_ID = "22222222-2222-4222-8222-222222222222";
const LINK_ID = "33333333-3333-4333-8333-333333333333";

describe("status labels and numbers", () => {
  it("labels the backend's statuses and states its thresholds", () => {
    assert.deepEqual(PROGRESS_STATUS_LABELS, {
      far_ahead: "Far ahead", ahead: "Ahead", on_track: "On track", behind: "Behind schedule", critical: "Critically behind",
    });
    assert.equal(
      statusRule({ far_ahead: 15, ahead: 5, behind: -5, critical: -15 }),
      "Far ahead at +15 percentage points or more, ahead at +5 or more; behind at −5 or worse, critical at −15 or worse.",
    );
    assert.match(WEIGHTING_LABELS.amount, /planned amount/);
    assert.match(WEIGHTING_LABELS.duration, /duration/);
  });

  it("formats percentages and signed slippage", () => {
    assert.equal(formatPercent(26.666), "26.67%");
    assert.equal(formatPercent(40), "40%");
    assert.equal(formatPercent(null), "—");
    assert.equal(formatSigned(-13.333), "−13.33");
    assert.equal(formatSigned(2.5), "+2.5");
    assert.equal(formatSigned(0), "0");
  });
});

describe("S-curve points", () => {
  const points = [
    { day: "2026-01-05", planned: 0, actual: 0 },
    { day: "2026-01-06", planned: 50, actual: 25 },
    { day: "2026-01-07", planned: 100, actual: null },
  ];

  it("maps 0% to the bottom and 100% to the top, and stops the actual line at the last verified day", () => {
    const geometry = curveGeometry(points, 200, 100, "2026-01-07");
    assert.equal(geometry.planned, "0,100 100,50 200,0");
    assert.equal(geometry.actual, "0,100 100,75");
    assert.deepEqual(geometry.xs, [0, 100, 200]);
    assert.equal(geometry.lastActual, 1);
    assert.equal(geometry.asOf, 2);
  });

  it("keeps values inside the plot and handles a single day or no actual data", () => {
    assert.equal(curveGeometry([{ day: "2026-01-05", planned: 130, actual: -4 }], 200, 100).planned, "0,0");
    assert.equal(curveGeometry([{ day: "2026-01-05", planned: 130, actual: -4 }], 200, 100).actual, "0,100");
    const none = curveGeometry(points.map((point) => ({ ...point, actual: null })), 200, 100, "2026-02-01");
    assert.equal(none.actual, "");
    assert.equal(none.lastActual, -1);
    assert.equal(none.asOf, -1);
  });

  it("snaps the crosshair to the nearest day", () => {
    assert.equal(nearestIndex([0, 100, 200], 40), 0);
    assert.equal(nearestIndex([0, 100, 200], 160), 2);
    assert.equal(nearestIndex([], 10), -1);
  });
});

describe("reading the backend's answers", () => {
  it("reads the progress answer, including 'not available'", () => {
    const progress = parseProjectProgress({
      available: true, as_of: "2026-01-10", weighting: "duration", planned_percent: 40, actual_percent: 26.67, slippage: -13.33, status: "behind",
      thresholds: { behind: -5, critical: -15 }, verified_logbooks: 1, last_verified_date: "2026-01-10",
      activities: [{ code: "A1", planned_percent: 60, actual_percent: 40 }, { code: 3 }],
      curve: [{ day: "2026-01-05", planned: 6.67, actual: 0, logbook: false }, { day: "2026-01-06", planned: 7, actual: 1 }, { day: 1 }], orphaned: [],
    });
    assert.equal(progress.status, "behind");
    assert.equal(progress.activities.length, 1);
    assert.equal(progress.curve.length, 1);
    const empty = parseProjectProgress({ available: false, as_of: "2026-01-10", status: null, thresholds: {} });
    assert.equal(empty.available, false);
    assert.deepEqual(empty.thresholds, { far_ahead: 15, ahead: 5, behind: -5, critical: -15 });
    for (const status of ["far_ahead", "ahead", "on_track", "behind", "critical"]) {
      assert.equal(parseProjectProgress({ available: true, as_of: "2026-01-10", status, thresholds: {} }).status, status);
    }
    assert.equal(parseProjectProgress({ available: true, as_of: "2026-01-10", status: "early", thresholds: {} }).status, null);
    assert.equal(parseProjectProgress({ as_of: "x" }), null);
  });

  it("shows '—' for actual, slippage and status, and the planned line only, before the first SWA", () => {
    const base = { available: true, as_of: "2026-01-10", status: "behind", thresholds: {}, actual_percent: 0, slippage: -40 };
    // Approved logbook work days are site records: without an SWA there is still no actual.
    const worked = parseProjectProgress({ ...base, activities: [{ code: "A1", planned_percent: 40, actual_percent: 0, work_days: 3 }] });
    assert.equal(hasSwaActual(worked), false);
    const withSwa = parseProjectProgress({ ...base, activities: [], swa: { as_of: "2026-01-08", actual_percent: 10, filename: "swa.xlsx" } });
    assert.equal(hasSwaActual(withSwa), true);
    const points = [{ day: "2026-01-05", planned: 0, actual: 0, logbook: true }, { day: "2026-01-06", planned: 50, actual: 0, logbook: false }];
    const planned = plannedOnly(points);
    assert.deepEqual(planned, [{ day: "2026-01-05", planned: 0, actual: null, logbook: false }, { day: "2026-01-06", planned: 50, actual: null, logbook: false }]);
    assert.equal(curveGeometry(planned, 200, 100).actual, ""); // no actual line
    assert.deepEqual(curveGeometry(planned, 200, 100).logbooks, []); // no actual points
    assert.equal(points[0].actual, 0); // the backend's values themselves are untouched
    assert.equal(NO_SWA_YET, "No SWA uploaded yet");

    const section = source("src/components/ProjectProgress.tsx");
    assert.match(section, /const recorded = ready !== null && hasSwaActual\(ready\);/);
    assert.match(section, /\{ready\?\.status && !recorded && <strong className="pg-status" title=\{NO_SWA_YET\}>—<\/strong>\}/);
    assert.match(section, /<div><dt>Actual<\/dt><dd>— <small>\{NO_SWA_YET\}<\/small><\/dd><\/div>/);
    assert.match(section, /<div><dt>Slippage<\/dt><dd>—<\/dd><\/div>/);
    assert.match(section, /<ProgressCurve points=\{recorded \? ready\.curve : plannedOnly\(ready\.curve\)\} asOf=\{ready\.as_of\} \/>/);
  });

  it("lists the verified logbooks never matched, each linking to its Match lines panel", () => {
    const progress = parseProjectProgress({
      available: true, as_of: "2026-01-10", status: "on_track", thresholds: {},
      unmatched_logbooks: [{ id: LOGBOOK_ID, log_date: "2026-01-07" }, { id: 3 }, "x"],
    });
    assert.deepEqual(progress.unmatched_logbooks, [{ id: LOGBOOK_ID, log_date: "2026-01-07" }]);
    assert.deepEqual(parseProjectProgress({ available: true, as_of: "2026-01-10", status: null, thresholds: {} }).unmatched_logbooks, []);
    assert.equal(matchLinesPath(PROJECT_ID, LOGBOOK_ID), `/dashboard/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}#${MATCH_LINES_ANCHOR}`);
    assert.match(source("src/components/LogbookActivityLinks.tsx"), /<section id=\{MATCH_LINES_ANCHOR\} className="pd-card no-print" aria-label="Activity Matching">/);
    const section = source("src/components/ProjectProgress.tsx");
    assert.match(section, /<Link href=\{matchLinesPath\(projectId, logbook\.id\)\}>\{formatProjectDate\(logbook\.log_date\)\}: Match lines<\/Link>/);
    assert.match(section, /matching runs only when requested/); // never started from the project page
  });
});

describe("the projects' local date", () => {
  it("is the Manila date, whatever the server's time zone", () => {
    assert.equal(PROJECT_TIME_ZONE, "Asia/Manila");
    assert.equal(manilaToday(new Date("2026-01-06T15:59:00Z")), "2026-01-06"); // 23:59 in Manila
    assert.equal(manilaToday(new Date("2026-01-06T16:00:00Z")), "2026-01-07"); // midnight in Manila
    assert.equal(manilaToday(new Date("2026-01-06T23:30:00Z")), "2026-01-07"); // 07:30 the next day
  });

  it("gives the Manila date of a backend timestamp, not its UTC date", () => {
    assert.equal(manilaDate("2026-10-20T16:30:00Z"), "2026-10-21"); // 00:30 the next day in Manila
    assert.equal(manilaDate("2026-10-20T16:30:00+00:00"), "2026-10-21");
    assert.equal(manilaDate("2026-10-20T15:59:59.123456+00:00"), "2026-10-20");
    assert.equal(manilaDate("2026-10-20T16:30:00"), "2026-10-21"); // no zone: UTC, as the backend stores
    assert.equal(manilaDate("2026-10-21T07:00:00+08:00"), "2026-10-21");
    assert.equal(manilaDate("not a date"), "not a date");
  });

  it("is used for every date shown from a backend timestamp", () => {
    for (const path of [
      "src/components/ContractorNotifications.tsx", "src/components/Alerts.tsx", "src/components/PertCpmRevisions.tsx",
      "src/components/PertCpmViewer.tsx", "src/components/ProjectMemoranda.tsx", "src/components/ProjectLogbooks.tsx",
    ]) {
      const code = source(path);
      assert.match(code, /formatProjectDate\(manilaDate\(/, path);
      assert.doesNotMatch(code, /_(at|date)\.slice\(0, 10\)/, path);
    }
  });

  it("is used for the progress and the logbook upload, never the server's own date", () => {
    for (const page of ["src/app/dashboard/projects/[projectId]/page.tsx", "src/app/dashboard/projects/[projectId]/logbooks/page.tsx"]) {
      assert.match(source(page), /const today = manilaToday\(\);/, page);
      assert.doesNotMatch(source(page), /toLocaleDateString\("en-CA"\)/, page);
    }
  });
});

describe("pages, routes and roles", () => {
  it("offers linking to site engineers only (the backend also requires membership)", () => {
    assert.equal(canRecordProgress("site_engineer"), true);
    for (const role of ["admin", "manager", "contractor", "pending"]) assert.equal(canRecordProgress(role), false, role);
  });

  it("uses this app's server routes, with ID checks", () => {
    assert.equal(logbookLinksUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/links`);
    assert.equal(logbookLinkUrl(PROJECT_ID, LOGBOOK_ID, LINK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/links/${LINK_ID}`);
    const links = source("src/app/api/projects/[projectId]/logbooks/[logbookId]/links/route.ts");
    assert.match(links, /if \(!isUuid\(projectId\) \|\| !isUuid\(logbookId\)\) return notFound\(\);/);
    for (const method of ["GET", "PUT"]) assert.match(links, new RegExp(`export async function ${method}\\(`));
    const one = source("src/app/api/projects/[projectId]/logbooks/[logbookId]/links/[linkId]/route.ts");
    assert.match(one, /!isUuid\(linkId\)/);
    assert.match(one, /export async function DELETE\(/);
  });

  it("shows the link panel only on verified logbooks and the progress card on the project page", () => {
    const logbookPage = source("src/app/dashboard/projects/[projectId]/logbooks/[logbookId]/page.tsx");
    assert.match(logbookPage, /logbook\.status === "verified" \? await loadLogbookLinks\(project\.id, logbook\.id\) : null/);
    assert.match(logbookPage, /canEdit=\{canRecordProgress\(user\.role\)\}/);
    const projectPage = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(projectPage, /loadProjectProgress\(project\.id, today\)/);
    assert.match(projectPage, /<ProjectProgress progress=\{progress\} projectId=\{project\.id\}>/);
  });

  it("draws the S-curve with a legend, end labels, a crosshair and keyboard reading", () => {
    const curve = source("src/components/ProgressCurve.tsx");
    assert.match(curve, /Planned \(cumulative\)/);
    assert.match(curve, /Actual \(SWA\)/);
    assert.match(curve, /className="pg-end-label"/);
    assert.match(curve, /onPointerMove=\{onPointer\}/);
    assert.match(curve, /event\.key !== "ArrowLeft" && event\.key !== "ArrowRight"/);
    assert.match(curve, /A verified logbook \(site record\)/); // a dot on each verified logbook date
    const card = source("src/components/ProjectProgress.tsx");
    assert.match(card, /STATUS_ICONS\[ready\.status\]/); // the status is never color alone
    // The activity table is replaced by the PERT-CPM progress sheet; the card explains both lines.
    assert.doesNotMatch(card, /<table|<caption>Activities: planned and actual progress/);
    assert.match(card, /the planned line is the cumulative plan of the baseline PERT-CPM\. The actual line is the total accomplishment to date of the\s+uploaded SWAs as encoded: 0 before the first SWA, then each SWA&apos;s total until the next one\./);
    assert.match(card, /Each dot is a verified logbook \(a site record\)\./);
  });
});
