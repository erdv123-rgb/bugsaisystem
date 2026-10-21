import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  alertSourceLabel,
  canReviewRevision,
  canSendLetters,
  canUploadRevision,
  EMPTY_LETTER,
  generalGeocodeUrl,
  generalWeatherUrl,
  notificationReadUrl,
  parseAlerts,
  parseGeneralLocation,
  parseNotifications,
  PROGRESS_NOTICE_TITLES,
  projectLettersUrl,
  revisionFileUrl,
  revisionReviewUrl,
  revisionsUrl,
  validateLetter,
  validateReview,
} from "../../src/lib/dashboard-feeds.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const page = (role) => source(`src/app/dashboard/${role}/page.tsx`);
const ID = "11111111-1111-4111-8111-111111111111";

describe("main dashboard sections by role (the backend also refuses other roles)", () => {
  it("shows Alerts on the manager dashboard only", () => {
    assert.match(page("manager"), /<ManagerAlerts alerts=\{alerts\.ok \? alerts\.data : \[\]\}/);
    assert.match(page("manager"), /loadManagerAlerts\(\)/);
    for (const role of ["admin", "site-engineer", "contractor", "pending"]) {
      assert.doesNotMatch(page(role), /ManagerAlerts|loadManagerAlerts/, role);
    }
  });

  it("shows Notifications on the contractor dashboard only", () => {
    assert.match(page("contractor"), /<ContractorNotifications initial=\{notifications\.ok \? notifications\.data\.notifications : \[\]\}/);
    assert.match(page("contractor"), /loadContractorNotifications\(\)/);
    for (const role of ["admin", "site-engineer", "manager", "pending"]) {
      assert.doesNotMatch(page(role), /ContractorNotifications|loadContractorNotifications/, role);
    }
  });

  it("gives every project role the general weather, but not the admin or pending users", () => {
    for (const role of ["manager", "site-engineer", "contractor"]) assert.match(page(role), /<GeneralWeather \/>/, role);
    for (const role of ["admin", "pending"]) assert.doesNotMatch(page(role), /GeneralWeather/, role);
  });

  it("keeps the existing dashboard content", () => {
    assert.match(page("admin"), /<AdminConsole currentUsername=\{data\.username\} \/>/);
    assert.match(page("admin"), /<DocumentWorkspace/);
    // The contractor homepage is view only: no upload form, the project cards show progress.
    assert.doesNotMatch(page("contractor"), /PertCpmUpload/);
    assert.match(page("contractor"), /<ProjectHome access="projects" projects=\{projects\} loadError=\{result\.ok \? undefined : result\.message\} progress=\{progress\} \/>/);
    assert.match(page("contractor"), /loadProjectProgress\(project\.id, today\)/);
    for (const role of ["manager", "site-engineer", "contractor"]) assert.match(page(role), /<ProjectHome access="projects"/, role);
  });

  it("lists every project on the manager homepage (managers open all projects)", () => {
    assert.match(page("manager"), /Promise\.all\(\[loadAllProjects\(\), loadManagerAlerts\(\)\]\)/);
    assert.doesNotMatch(page("manager"), /loadMyProjects/);
    assert.match(page("manager"), /<ProjectHome access="projects" projects=\{result\.ok \? result\.projects : \[\]\}/);
    // Site engineers and contractors keep their own projects.
    for (const role of ["site-engineer", "contractor"]) assert.match(page(role), /loadMyProjects\(\)/, role);
  });

  it("loads alerts and notifications from their own backend endpoints", () => {
    const feeds = source("src/lib/feeds.ts");
    assert.match(feeds, /load\("\/api\/v1\/alerts"/);
    assert.match(feeds, /load\("\/api\/v1\/notifications"/);
  });
});

describe("manager alerts", () => {
  const ALERTS = [
    { id: "a1", kind: "plan_change_confirmed", title: "Significant plan change confirmed (PERT-CPM revision 1)", project_id: ID, project_name: "Science Building", project_code: "PRJ-1", event_date: "2026-10-10T02:00:00Z", source: { file_id: "f", filename: "rev.pdf", revision_id: "r", revision_number: 1 }, status: "Confirmed by juan", detail: "Critical path moved.", actor: "juan" },
    { id: "a2", kind: "pert_cpm_uploaded", title: "PERT-CPM uploaded (original baseline)", project_id: ID, project_name: "Science Building", project_code: "PRJ-1", event_date: "2026-10-01T02:00:00Z", source: { file_id: "g", filename: "plan.pdf", revision_id: null, revision_number: null }, status: "New file uploaded; this is the project's original baseline", detail: null, actor: "pedro" },
    { id: "bad", kind: "made_up" },
  ];

  it("keeps only real alert kinds", () => {
    assert.deepEqual(parseAlerts(ALERTS).map((alert) => alert.id), ["a1", "a2"]);
    assert.equal(parseAlerts({}), null);
  });

  it("names the source record", () => {
    assert.equal(alertSourceLabel(ALERTS[0].source), "Revision 1 · rev.pdf");
    assert.equal(alertSourceLabel(ALERTS[1].source), "plan.pdf");
  });

  it("shows project, date, source and status of confirmed plan changes", () => {
    const card = source("src/components/ManagerAlerts.tsx");
    for (const label of ["Project", "Source", "Status"]) assert.match(card, new RegExp(`<dt>${label}</dt>`));
    assert.match(card, /formatProjectDate\(manilaDate\(alert\.event_date\)\)/);
    assert.match(card, /PERT-CPM revisions confirmed as significant plan changes after review/);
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

  it("checks a letter before sending it", () => {
    const form = { ...EMPTY_LETTER, recipient_id: ID, subject: " Revised roofing dates ", body: " Please confirm. " };
    assert.deepEqual(validateLetter(form), { ok: true, payload: { recipient_id: ID, category: "plan_change", subject: "Revised roofing dates", body: "Please confirm.", revision_id: null } });
    assert.match(validateLetter({ ...form, recipient_id: "" }).message, /Choose the contractor/);
    assert.match(validateLetter({ ...form, subject: " " }).message, /subject/);
    assert.match(validateLetter({ ...form, body: "" }).message, /Write the letter/);
    assert.match(validateLetter({ ...form, category: "gossip" }).message, /what the letter is about/);
  });

  it("offers letters on the project page to managers only, addressed to contractor members", () => {
    const projectPage = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(projectPage, /const managing = canSendLetters\(user\.role\);/);
    assert.match(projectPage, /\{managing && letters && members && \(/);
    assert.match(projectPage, /members\.data\.filter\(\(member\) => member\.role === "contractor"\)/);
    assert.equal(canSendLetters("manager"), true);
    for (const role of ["admin", "site_engineer", "contractor", "pending"]) assert.equal(canSendLetters(role), false, role);
    assert.equal(projectLettersUrl(ID), `/api/projects/${ID}/letters`);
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
      "src/app/api/projects/[projectId]/letters/route.ts",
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
