import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  buildLinkBody,
  canRecordProgress,
  checkAccomplishment,
  curveGeometry,
  describeLink,
  formatPercent,
  formatSigned,
  logbookLinksUrl,
  logbookLinkUrl,
  nearestIndex,
  normalizeWords,
  parseLogbookLinks,
  parseProjectProgress,
  PROGRESS_STATUS_LABELS,
  statusRule,
  suggestMatches,
  WEIGHTING_LABELS,
} from "../../src/lib/progress.ts";
import { manilaDate, manilaToday, PROJECT_TIME_ZONE } from "../../src/lib/local-date.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const LOGBOOK_ID = "22222222-2222-4222-8222-222222222222";
const LINK_ID = "33333333-3333-4333-8333-333333333333";
const GLOSSARY = [["conc.", "Concrete"], ["ftg.", "Footing"], ["CHB", "Concrete Hollow Block"]];

const excavation = { code: "A1", description: "Excavation for footings", unit: "cu.m.", quantity: 50, uses_quantity: true, recorded_percent: 40, planned_start: "2026-01-05", planned_finish: "2026-01-14" };
const pouring = { code: "B2", description: "Pouring of footing concrete", unit: null, quantity: null, uses_quantity: false, recorded_percent: 70, planned_start: "2026-01-15", planned_finish: "2026-01-19" };
const link = (changes = {}) => ({
  id: LINK_ID, link_type: "activity", activity_code: "A1", quantity: 20, unit: "cu.m.", percent: null, activity_missing: false,
  entered_by: "juan", entered_at: "2026-01-10T08:00:00Z", updated_by: "juan", updated_at: "2026-01-10T08:00:00Z", ...changes,
});

describe("match suggestions (never applied automatically)", () => {
  const activities = [excavation, pouring, { code: "A", description: "Site clearing", uses_quantity: false, recorded_percent: 0 }, { code: "CHB1", description: "Masonry walls", uses_quantity: false, recorded_percent: 0 }];

  it("puts an activity code written in the line first", () => {
    const [first] = suggestMatches("A1 excavation of footings, grid 1-4", activities, GLOSSARY);
    assert.deepEqual(first, { code: "A1", reason: "code in the line", score: 2 });
    assert.equal(suggestMatches("Laying of CHB1 walls", activities)[0].code, "CHB1");
  });

  it("does not take a one-letter code from an ordinary word", () => {
    assert.ok(!suggestMatches("A crew cleaned a site", activities).some((item) => item.code === "A" && item.reason === "code in the line"));
    assert.ok(!suggestMatches("a1 dug", activities).some((item) => item.reason === "code in the line")); // codes are case-sensitive
  });

  it("matches description words, with glossary abbreviations written out", () => {
    const suggestions = suggestMatches("Pouring of conc. ftg. F-1", activities, GLOSSARY);
    assert.equal(suggestions[0].code, "B2");
    assert.equal(suggestions[0].reason, "3 matching words");
    assert.deepEqual(normalizeWords("Pouring of conc. ftg.", GLOSSARY), ["pouring", "concrete", "footing"]);
    // Without the glossary only "pouring" is shared (1 of 3 words): below the minimum, so nothing.
    assert.deepEqual(suggestMatches("Pouring of conc. ftg.", activities), []);
  });

  it("offers nothing below the minimum word share, and at most three", () => {
    assert.deepEqual(suggestMatches("Housekeeping and hauling of debris", activities, GLOSSARY), []);
    const many = Array.from({ length: 5 }, (_, n) => ({ code: `X${n}`, description: "Concrete works" }));
    assert.equal(suggestMatches("concrete works", many).length, 3);
  });
});

describe("accomplishment input (checked again by the backend)", () => {
  it("asks for the activity's unit or a percent", () => {
    assert.equal(checkAccomplishment(excavation, "", null), "Enter the quantity done that day (cu.m.).");
    assert.equal(checkAccomplishment(pouring, " ", null), "Enter the percent of the activity done that day.");
    assert.equal(checkAccomplishment(excavation, "ten", null), "Enter a number.");
    assert.equal(checkAccomplishment(excavation, "-1", null), "Enter a quantity of 0 or more.");
    assert.equal(checkAccomplishment(pouring, "120", null), "Enter a percent from 0 to 100.");
    assert.equal(checkAccomplishment(excavation, "30", null), null); // 40% + 60% = 100%
  });

  it("refuses a total above 100% and says what is left", () => {
    assert.equal(checkAccomplishment(excavation, "31", null), "Activity A1 would reach 102%. At most 30 cu.m. can still be recorded.");
    assert.equal(checkAccomplishment(pouring, "40", null), "Activity B2 would reach 110%. At most 30% can still be recorded.");
  });

  it("replaces the line's own saved value when correcting it", () => {
    // 40% recorded includes this line's 20 cu.m. (40%): correcting it to 50 cu.m. reaches exactly 100%.
    assert.equal(checkAccomplishment(excavation, "50", link({ quantity: 20 })), null);
    assert.match(checkAccomplishment(excavation, "50", link({ quantity: 10 })), /would reach 120%/);
    assert.equal(checkAccomplishment(pouring, "100", link({ activity_code: "B2", quantity: null, percent: 70, unit: null })), null);
  });

  it("builds the request body for each choice", () => {
    const line = { category: "Civil/ Structural Works", line_index: 2 };
    assert.deepEqual(buildLinkBody(line, { kind: "activity", activity: excavation, value: 12.5 }), { ...line, link_type: "activity", activity_code: "A1", quantity: 12.5 });
    assert.deepEqual(buildLinkBody(line, { kind: "activity", activity: pouring, value: 15 }), { ...line, link_type: "activity", activity_code: "B2", percent: 15 });
    assert.deepEqual(buildLinkBody(line, { kind: "not_activity" }), { ...line, link_type: "not_activity" });
  });

  it("describes a saved link", () => {
    assert.equal(describeLink(link()), "A1: 20 cu.m.");
    assert.equal(describeLink(link({ quantity: null, unit: null, percent: 15 })), "A1: 15%");
    assert.equal(describeLink(link({ link_type: "not_activity", activity_code: null })), "Not a PERT-CPM activity");
  });
});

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
  it("keeps only well-formed lines, links and activities", () => {
    const parsed = parseLogbookLinks({
      logbook_id: LOGBOOK_ID, log_date: "2026-01-10", linkable: true,
      lines: [{ category: "Civil/ Structural Works", line_index: 0, text: "A1 dig", link: link() }, { category: "x", line_index: "0", text: "bad", link: null }],
      activities: [excavation, { code: "Z" }],
      glossary: [["RSB", "Reinforcing Steel Bar"], ["bad"]],
    });
    assert.equal(parsed.lines.length, 1);
    assert.deepEqual(parsed.activities.map((item) => item.code), ["A1"]);
    assert.deepEqual(parsed.glossary, [["RSB", "Reinforcing Steel Bar"]]);
    assert.equal(parseLogbookLinks({ linkable: true }), null);
  });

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
      "src/components/ContractorNotifications.tsx", "src/components/ManagerAlerts.tsx", "src/components/PertCpmRevisions.tsx",
      "src/components/PertCpmViewer.tsx", "src/components/ProjectActivities.tsx", "src/components/ProjectLetters.tsx", "src/components/ProjectLogbooks.tsx",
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
    assert.match(projectPage, /<ProjectProgress progress=\{progress\} \/>/);
  });

  it("never links automatically: a suggestion only fills the choice, the site engineer saves", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.match(panel, /onClick=\{\(\) => setDraft\(line, \{ choice: item\.code \}\)\}/);
    assert.doesNotMatch(panel, /useEffect/);
    // Only the Save link and Save all buttons send links.
    assert.equal((panel.match(/method: "PUT"/g) ?? []).length, 2);
    assert.match(panel, /onClick=\{\(\) => save\(line\)\}/);
    assert.match(panel, /onClick=\{saveAll\}/);
  });

  it("draws the S-curve with a legend, end labels, a crosshair and keyboard reading", () => {
    const curve = source("src/components/ProgressCurve.tsx");
    assert.match(curve, /Planned \(cumulative\)/);
    assert.match(curve, /Actual \(verified logbooks\)/);
    assert.match(curve, /className="pg-end-label"/);
    assert.match(curve, /onPointerMove=\{onPointer\}/);
    assert.match(curve, /event\.key !== "ArrowLeft" && event\.key !== "ArrowRight"/);
    const card = source("src/components/ProjectProgress.tsx");
    assert.match(card, /STATUS_ICONS\[progress\.status\]/); // the status is never color alone
    assert.match(card, /<caption>Activities: planned and actual progress<\/caption>/);
  });
});
