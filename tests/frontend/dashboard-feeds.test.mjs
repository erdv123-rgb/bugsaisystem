import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  ALERT_KIND_LABELS,
  alertSourceLabel,
  daysBetween,
  slippageNote,
  canReviewRevision,
  canUploadRevision,
  generalGeocodeUrl,
  generalWeatherUrl,
  notificationReadUrl,
  parseAlerts,
  parseGeneralLocation,
  parseNotifications,
  PROGRESS_NOTICE_TITLES,
  revisionFileUrl,
  revisionReviewUrl,
  revisionsUrl,
  validateReview,
} from "../../src/lib/dashboard-feeds.ts";
import { formatProjectDate } from "../../src/lib/project-home.ts";
import { formatSigned } from "../../src/lib/progress.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const page = (role) => source(`src/app/dashboard/${role}/page.tsx`);
const ID = "11111111-1111-4111-8111-111111111111";

describe("main dashboard sections by role (the backend also refuses other roles)", () => {
  it("shows Alerts to managers, site engineers and contractors, not the admin or pending users", () => {
    for (const role of ["manager", "site-engineer", "contractor"]) {
      assert.match(page(role), /<Alerts alerts=\{alerts\.ok \? alerts\.data\.alerts : \[\]\} weatherUnavailable=\{alerts\.ok \? alerts\.data\.weather_unavailable : \[\]\}/, role);
      assert.match(page(role), /loadAlerts\(\)/, role);
    }
    for (const role of ["admin", "pending"]) assert.doesNotMatch(page(role), /Alerts|loadAlerts/, role);
  });

  it("shows Notifications on the contractor dashboard only", () => {
    assert.match(page("contractor"), /<ContractorNotifications initial=\{notifications\.ok \? notifications\.data\.notifications : \[\]\}/);
    assert.match(page("contractor"), /loadContractorNotifications\(\)/);
    for (const role of ["admin", "site-engineer", "manager", "pending"]) {
      assert.doesNotMatch(page(role), /ContractorNotifications|loadContractorNotifications/, role);
    }
  });

  it("shows no general weather and location card on any main dashboard", () => {
    for (const role of ["admin", "manager", "site-engineer", "contractor", "pending"]) assert.doesNotMatch(page(role), /GeneralWeather/, role);
  });

  it("shows no contractor companies panel on the project homepage", () => {
    assert.doesNotMatch(source("src/components/ProjectHome.tsx"), /project-home-companies|Contractor companies/);
  });

  it("keeps the existing dashboard content", () => {
    assert.match(page("admin"), /<AdminConsole currentUsername=\{data\.username\} \/>/);
    assert.doesNotMatch(page("admin"), /DocumentWorkspace/);
    // The contractor homepage is view only: no upload form, the project cards show progress.
    assert.doesNotMatch(page("contractor"), /PertCpmUpload/);
    assert.match(page("contractor"), /<ProjectHome access="projects" projects=\{projects\} loadError=\{result\.ok \? undefined : result\.message\} progress=\{progress\} \/>/);
    assert.match(page("contractor"), /loadProgressByProject\(projects, today\)/);
    for (const role of ["manager", "site-engineer", "contractor"]) assert.match(page(role), /<ProjectHome access="projects"/, role);
  });

  it("lists every project on the manager homepage (managers open all projects)", () => {
    assert.match(page("manager"), /Promise\.all\(\[loadAllProjects\(\), loadAlerts\(\)\]\)/);
    assert.doesNotMatch(page("manager"), /loadMyProjects/);
    assert.match(page("manager"), /const projects = result\.ok \? result\.projects : \[\];/);
    assert.match(page("manager"), /<ProjectHome access="projects" projects=\{projects\}/);
    // Site engineers and contractors keep their own projects.
    for (const role of ["site-engineer", "contractor"]) assert.match(page(role), /loadMyProjects\(\)/, role);
  });

  it("loads alerts and notifications from their own backend endpoints", () => {
    const feeds = source("src/lib/feeds.ts");
    assert.match(feeds, /load\("\/api\/v1\/alerts"/);
    assert.match(feeds, /load\("\/api\/v1\/notifications"/);
  });
});

describe("dashboard alerts", () => {
  const NO_SOURCE = { file_id: null, filename: null, revision_id: null, revision_number: null };
  const common = { project_id: ID, project_name: "Science Building", project_code: "PRJ-1", actor: null };
  const SLIPPAGE = { as_of: "2026-11-17", planned_percent: 40, actual_percent: 22.75, slippage: -17.25, latest_verified_date: "2026-11-02", verified_logbooks: 3 };
  const WEATHER = {
    forecast_date: "2026-11-18", conditions: ["Gusts up to 95 km/h", "Thunderstorm"], weather_code: 95, temperature_max: 30, apparent_temperature_max: 34,
    precipitation_sum: 12, wind_speed_max: 45, wind_gusts_max: 95, has_schedule: true, fetched_at: "2026-11-17T01:00:00Z", stale: false,
    activities: [{ date: "2026-11-18", code: "C-1", description: "Concrete pouring", setting: "likely-outdoor", is_critical: true, risks: ["weather_storm"], reason: "Likely outdoor work." }],
  };
  const ALERTS = [
    { ...common, id: "s1", kind: "slippage_critical", title: "Critically behind schedule", event_date: "2026-11-17T01:00:00Z", source: NO_SOURCE, status: "As of 2026-11-17 ...", detail: null, slippage: SLIPPAGE, weather: null },
    { ...common, id: "w1", kind: "weather_storm", title: "Typhoon / storm conditions forecast", event_date: "2026-11-18T00:00:00+08:00", source: NO_SOURCE, status: "Forecast for 2026-11-18", detail: "Gusts up to 95 km/h", slippage: null, weather: WEATHER },
    { ...common, id: "a1", kind: "plan_change_confirmed", title: "Significant plan change confirmed (PERT-CPM revision 1)", event_date: "2026-10-10T02:00:00Z", source: { file_id: "f", filename: "rev.pdf", revision_id: "r", revision_number: 1 }, status: "Confirmed by juan", detail: "Critical path moved.", actor: "juan" },
    { ...common, id: "a2", kind: "pert_cpm_uploaded", title: "PERT-CPM uploaded (original baseline)", event_date: "2026-10-01T02:00:00Z", source: { file_id: "g", filename: "plan.pdf", revision_id: null, revision_number: null }, status: "New file uploaded; this is the project's original baseline", detail: null, actor: "pedro" },
    { id: "bad", kind: "made_up" },
    { ...common, id: "s2", kind: "slippage_behind", event_date: "x", slippage: null }, // missing its figures
    { ...common, id: "w2", kind: "weather_heat", event_date: "x", weather: { forecast_date: "2026-11-19" } }, // missing its facts
  ];

  it("keeps real alerts with their facts and the projects without a forecast", () => {
    const parsed = parseAlerts({ alerts: ALERTS, weather_unavailable: [{ project_id: ID, project_name: "Gym", project_code: "PRJ-2" }, { project_id: 5 }] });
    assert.deepEqual(parsed.alerts.map((alert) => alert.id), ["s1", "w1", "a1", "a2"]);
    assert.deepEqual(parsed.alerts[0].slippage, SLIPPAGE);
    assert.deepEqual(parsed.alerts[1].weather, WEATHER);
    assert.equal(parsed.alerts[2].slippage, null);
    assert.deepEqual(parsed.weather_unavailable, [{ project_id: ID, project_name: "Gym", project_code: "PRJ-2" }]);
    assert.deepEqual(parseAlerts({ alerts: [] }), { alerts: [], weather_unavailable: [] });
    assert.equal(parseAlerts({}), null);
    assert.equal(parseAlerts(ALERTS), null); // the old list shape
  });

  it("labels each kind and writes the progress figures as on the progress card", () => {
    assert.equal(ALERT_KIND_LABELS.slippage_critical, "Critical slippage");
    assert.equal(ALERT_KIND_LABELS.weather_storm, "Severe weather");
    assert.equal(ALERT_KIND_LABELS.weather_heat, "Extreme heat");
    const card = source("src/components/Alerts.tsx");
    // Slippage in percentage points with a true minus sign ("−67.43 percentage points"), never "-67.43%".
    assert.match(card, /<strong>\{formatSigned\(facts\.slippage\)\}<\/strong> <small>percentage points<\/small>/);
    assert.match(card, /formatPercent\(facts\.planned_percent\)/);
    assert.match(card, /formatPercent\(facts\.actual_percent\)/);
    assert.equal(formatSigned(-67.43), "−67.43");
  });

  it("writes the Note's dates like the rest of the box", () => {
    const facts = { as_of: "2026-11-17", planned_percent: 70, actual_percent: 2.57, slippage: -67.43, latest_verified_date: "2026-04-07", verified_logbooks: 1, latest_swa_date: "2026-10-31" };
    // The actual comes only from the SWA: the Note names it (the logbook date does not matter).
    assert.equal(slippageNote(facts, formatProjectDate), "Actual from the SWA as of Oct 31, 2026; it is held until the next SWA is uploaded.");
    assert.equal(slippageNote({ ...facts, latest_verified_date: null }, formatProjectDate), slippageNote(facts, formatProjectDate));
    const none = "No SWA uploaded yet: the actual progress comes only from the SWA the Manager uploads.";
    assert.equal(slippageNote({ ...facts, latest_swa_date: null }, formatProjectDate), none);
    const { latest_swa_date: _, ...older } = facts; // an older backend: no SWA date sent
    assert.equal(slippageNote(older, formatProjectDate), none);
    assert.match(source("src/components/Alerts.tsx"), /<dt>Latest SWA<\/dt>/);
    assert.equal(daysBetween("2026-04-07", "2026-11-17"), 224);
    assert.equal(daysBetween("bad", "2026-11-17"), null);
    assert.match(source("src/components/Alerts.tsx"), /slippageNote\(facts, formatProjectDate\)/);
  });

  it("names the source record", () => {
    assert.equal(alertSourceLabel(ALERTS[2].source), "Revision 1 · rev.pdf");
    assert.equal(alertSourceLabel(ALERTS[3].source), "plan.pdf");
  });

  it("shows each alert with its project and the facts of its kind", () => {
    const card = source("src/components/Alerts.tsx");
    // Only the "Alerts" title, with no description line under it.
    assert.match(card, /<h2>Alerts<\/h2>/);
    assert.doesNotMatch(card, /pd-card-sub/);
    assert.doesNotMatch(card, /across your projects|uploaded by contractors before managers took over/);
    // The project is on the line under the title (always shown); the facts are under "Details".
    assert.match(card, /<p className="md-alert-when">/);
    assert.match(card, /<details className="md-alert-details">/);
    for (const label of ["Source", "Status", "Planned", "Actual", "Slippage", "Latest verified logbook", "Forecast date", "Condition"]) {
      assert.match(card, new RegExp(`<dt>${label}</dt>`), label);
    }
    assert.match(card, /<Link href=\{`\/dashboard\/projects\/\$\{alert\.project_id\}`\}>\{alert\.project_name\}<\/Link> \(\{alert\.project_code\}\)/);
    assert.match(card, /formatProjectDate\(manilaDate\(alert\.event_date\)\)/);
    assert.match(card, /Activities planned this day to review:/);
    assert.match(card, /No outdoor or critical PERT-CPM activity is planned for this day\./);
    assert.match(card, /The weather forecast could not be checked for/);
  });
});

describe("contractor notifications and manager letters", () => {
  it("counts unread letters and drops malformed items", () => {
    const parsed = parseNotifications({ unread_count: 99, notifications: [
      { id: "n1", read: false, read_at: null, created_at: "x", letter: { subject: "Roofing dates" } },
      { id: "n2", read: true, read_at: "y", created_at: "x", letter: { subject: "Concern" } },
      { id: "n3" },
    ] });
    assert.equal(parsed.notifications.length, 2);
    assert.equal(parsed.unread_count, 1);
    assert.equal(parseNotifications(null), null);
  });

  it("reads progress status notices beside letters", () => {
    const progress = { project_id: ID, project_name: "Gents Dormitory", project_code: "PRJ-1", status: "critical", message: "As of 2026-10-20 the project is critically behind schedule: planned 54%, actual 33%, slippage -21%." };
    const parsed = parseNotifications({ notifications: [
      { id: "n1", kind: "progress_status", read: false, read_at: null, created_at: "2026-10-20T08:00:00Z", letter: null, progress },
      { id: "n2", kind: "letter", read: true, read_at: "y", created_at: "x", letter: { subject: "Concern" }, progress: null },
      { id: "n3", kind: "progress_status", read: false, letter: null, progress: { status: "behind" } }, // no message: dropped
    ] });
    assert.deepEqual(parsed.notifications.map((item) => [item.id, item.kind]), [["n1", "progress_status"], ["n2", "letter"]]);
    assert.equal(parsed.unread_count, 1);
    assert.deepEqual(parsed.notifications[0].progress, progress);
    assert.equal(PROGRESS_NOTICE_TITLES.critical, "Critically behind schedule");
    assert.equal(PROGRESS_NOTICE_TITLES.far_ahead, "Far ahead of schedule");
    const card = source("src/components/ContractorNotifications.tsx");
    assert.match(card, /<strong>\{PROGRESS_NOTICE_TITLES\[item\.progress\.status\]\}<\/strong>/);
    assert.match(card, /<p className="md-letter-body">\{item\.progress\.message\}<\/p>/);
  });

  it("reads confirmed plan change notices", () => {
    const planChange = { project_id: ID, project_name: "Gents Dormitory", project_code: "PRJ-1", revision_id: ID, revision_number: 2, reviewed_by: "juan", message: "PERT-CPM revision 2 was confirmed as a significant plan change." };
    const parsed = parseNotifications({ notifications: [
      { id: "n1", kind: "plan_change", read: false, read_at: null, created_at: "2026-10-20T08:00:00Z", letter: null, progress: null, plan_change: planChange },
      { id: "n2", kind: "plan_change", read: false, letter: null, progress: null, plan_change: { revision_number: 3 } }, // no message: dropped
    ] });
    assert.deepEqual(parsed.notifications.map((item) => [item.id, item.kind]), [["n1", "plan_change"]]);
    assert.deepEqual(parsed.notifications[0].plan_change, planChange);
    const card = source("src/components/ContractorNotifications.tsx");
    assert.match(card, /<strong>PERT-CPM revision \{item\.plan_change\.revision_number\} confirmed<\/strong>/);
    assert.match(card, /<p className="md-letter-body">\{item\.plan_change\.message\}<\/p>/);
  });

  it("marks a letter read when the contractor opens it", () => {
    const card = source("src/components/ContractorNotifications.tsx");
    assert.match(card, /onToggle=\{\(event\) => \(event\.currentTarget\.open \? void markRead\(item\) : undefined\)\}/);
    assert.match(card, /requestJson<ContractorNotification>\(notificationReadUrl\(item\.id\), \{ method: "POST" \}/);
    assert.match(card, /\{item\.read \? "Read" : "Unread"\}/);
    assert.equal(notificationReadUrl(ID), `/api/notifications/${ID}/read`);
  });

  it("loads the contractor members for the manager, who sends the memoranda to them", () => {
    const projectPage = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(projectPage, /editMemoranda \? loadProjectMembers\(projectId\) : null/);
    assert.match(projectPage, /members\?\.ok \? members\.data\.filter\(\(member\) => member\.role === "contractor"\) : \[\]/);
  });
});

describe("PERT-CPM revisions and review", () => {
  it("only an explicit decision with a note confirms a plan change", () => {
    assert.match(validateReview({ decision: "", note: "ok" }).message, /significant plan change/);
    assert.match(validateReview({ decision: "confirmed_significant", note: "  " }).message, /review note/);
    assert.deepEqual(validateReview({ decision: "not_significant", note: " Title block only. " }), { ok: true, payload: { decision: "not_significant", note: "Title block only." } });
  });

  it("offers upload to managers and review to managers and site engineers", () => {
    assert.equal(canUploadRevision("manager"), true);
    for (const role of ["admin", "contractor", "site_engineer", "pending"]) assert.equal(canUploadRevision(role), false, role);
    assert.equal(canReviewRevision("manager"), true);
    assert.equal(canReviewRevision("site_engineer"), true);
    for (const role of ["admin", "contractor", "pending"]) assert.equal(canReviewRevision(role), false, role);
  });

  it("says an upload is not a plan change until it is reviewed, and keeps the baseline", () => {
    const card = source("src/components/PertCpmRevisions.tsx");
    assert.match(card, /It is not a confirmed plan change until it is reviewed below\./);
    assert.match(card, /The original baseline above is never replaced\./);
    assert.match(card, /the contractor is then notified/);
    assert.match(card, /Summary of changes:/);
    assert.equal(revisionsUrl(ID), `/api/projects/${ID}/pert-cpm/revisions`);
    assert.equal(revisionFileUrl(ID, ID), `/api/projects/${ID}/pert-cpm/revisions/${ID}/file`);
    assert.equal(revisionReviewUrl(ID, ID), `/api/projects/${ID}/pert-cpm/revisions/${ID}/review`);
  });

  it("forwards only well-formed IDs to the backend", () => {
    for (const route of [
      "src/app/api/projects/[projectId]/pert-cpm/revisions/route.ts",
      "src/app/api/projects/[projectId]/pert-cpm/revisions/[revisionId]/file/route.ts",
      "src/app/api/projects/[projectId]/pert-cpm/revisions/[revisionId]/review/route.ts",
      "src/app/api/notifications/[notificationId]/read/route.ts",
    ]) {
      assert.match(source(route), /isUuid\(/, route);
    }
  });
});

describe("general weather and location", () => {
  it("reads a saved location safely and rejects invalid ones", () => {
    assert.deepEqual(parseGeneralLocation('{"name":"Manila","latitude":14.5995,"longitude":120.9842}'), { name: "Manila", latitude: 14.5995, longitude: 120.9842 });
    for (const bad of [null, "", "not json", '{"name":"","latitude":1,"longitude":1}', '{"name":"X","latitude":95,"longitude":1}', '{"name":"X","latitude":"1","longitude":1}']) {
      assert.equal(parseGeneralLocation(bad), null, String(bad));
    }
  });

  it("asks this app's server for weather and places", () => {
    assert.equal(generalWeatherUrl({ latitude: 14.59951, longitude: 120.98421 }), "/api/weather?latitude=14.5995&longitude=120.9842");
    assert.equal(generalGeocodeUrl("Tuguegarao City"), "/api/geocode?q=Tuguegarao+City");
    assert.match(source("src/app/api/weather/route.ts"), /proxyToBackend\(`\/api\/v1\/weather\?/);
    assert.match(source("src/app/api/geocode/route.ts"), /proxyToBackend\(`\/api\/v1\/geocode\?/);
  });

  it("works without projects, reuses the map and forecast, and is never a site location", () => {
    const card = source("src/components/GeneralWeather.tsx");
    assert.match(card, /dynamic\(\(\) => import\("\.\/ProjectMapCanvas"\), \{\s*ssr: false,/);
    assert.match(card, /<ForecastDetails weather=\{weather\} \/>/);
    assert.match(card, /This is not a construction site: each project&apos;s weather uses that project&apos;s own location\./);
    assert.match(card, /Search for a city or place to see its current weather and 7-day forecast\./);
    assert.doesNotMatch(card, /\/api\/projects|PATCH|loadMyProjects/);
    // The chosen place is remembered only in this browser, and storage errors are tolerated.
    assert.match(card, /try \{\s*return parseGeneralLocation\(window\.localStorage\.getItem\(GENERAL_LOCATION_KEY\)\);\s*\} catch/);
  });
});
