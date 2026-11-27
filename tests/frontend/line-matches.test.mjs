import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { verifiedMessage } from "../../src/lib/daily-logbooks.ts";
import {
  buildLinkBody,
  formatConfidence,
  initialChoice,
  LINE_MATCH_FAILED,
  lineBody,
  lineState,
  logbookMatchesUrl,
  logbookRejectUrl,
  MATCHING_POLL_MS,
  matchingView,
  parseLogbookLinks,
  proposedBatch,
  searchActivities,
} from "../../src/lib/progress.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const LOGBOOK_ID = "22222222-2222-4222-8222-222222222222";
const CIVIL = "Civil/ Structural Works";

const match = (changes = {}) => ({
  activity_code: "A1", confidence: 0.92, reason: "Digging is the excavation.", status_hint: null, category: "proposed", decision: "pending",
  decided_by: null, model: "gemini", ...changes,
});
const link = (changes = {}) => ({
  id: "33333333-3333-4333-8333-333333333333", link_type: "activity", activity_code: "A1", completed: false, activity_missing: false,
  entered_by: "juan", entered_at: "2026-01-10T08:00:00Z", updated_by: "juan", updated_at: "2026-01-10T08:00:00Z", ...changes,
});
const line = (index, changes = {}) => ({ category: CIVIL, line_index: index, text: `line ${index}`, states_completion: false, match: null, link: null, ...changes });

describe("the AI's matches and the site engineer's decisions", () => {
  it("pre-selects the approved activity, else a proposal still waiting, else nothing", () => {
    assert.equal(initialChoice(line(0, { link: link({ activity_code: "B2" }), match: match() })), "B2");
    assert.equal(initialChoice(line(0, { link: link({ link_type: "not_activity", activity_code: null }) })), ""); // an older link: no activity chosen
    assert.equal(initialChoice(line(0, { match: match() })), "A1");
    assert.equal(initialChoice(line(0, { match: match({ category: "needs_review", confidence: 0.6 }) })), "A1"); // shown, still to be checked
    assert.equal(initialChoice(line(0, { match: match({ decision: "rejected" }) })), "");
    assert.equal(initialChoice(line(0, { match: match({ activity_code: null, category: "unmatched" }) })), "");
    assert.equal(initialChoice(line(0)), "");
  });

  it("says what each line counts for", () => {
    assert.equal(lineState(line(0, { match: match() })), "Proposed: A1 (92% confidence)");
    assert.equal(lineState(line(0, { match: match({ category: "needs_review", confidence: 0.6 }) })), "Needs review: A1 (60% confidence)");
    assert.equal(lineState(line(0, { match: match({ activity_code: null, category: "unmatched" }) })), "No matching PERT-CPM activity found");
    assert.equal(lineState(line(0, { match: match({ decision: "rejected" }) })), "Match rejected: not counted");
    assert.equal(lineState(line(0, { link: link({ completed: true }) })), "Approved: A1, completed");
    assert.equal(lineState(line(0, { link: link({ link_type: "not_activity", activity_code: null }) })), "Not a PERT-CPM activity"); // older links still read
    assert.equal(lineState(line(0)), "Not matched yet");
    assert.equal(formatConfidence(0.745), "75%");
  });

  it("builds request bodies without any quantity or percent", () => {
    const target = { category: CIVIL, line_index: 2 };
    assert.deepEqual(buildLinkBody(target, { code: "A1", completed: true }), { ...target, link_type: "activity", activity_code: "A1", completed: true });
    assert.deepEqual(lineBody({ ...target, text: "x" }), target);
  });

  it("approves in bulk only the proposed matches still waiting, and never a completion", () => {
    const lines = [
      line(0, { match: match() }),
      line(1, { match: match({ category: "needs_review", confidence: 0.5 }) }),
      line(2, { match: match({ activity_code: null, category: "unmatched" }) }),
      line(3, { match: match({ decision: "rejected" }) }),
      line(4, { match: match({ decision: "approved" }), link: link() }),
      line(5, { match: match({ activity_code: "B2", status_hint: "completed" }), states_completion: true }),
    ];
    assert.deepEqual(proposedBatch(lines), [
      { category: CIVIL, line_index: 0, link_type: "activity", activity_code: "A1", completed: false },
      { category: CIVIL, line_index: 5, link_type: "activity", activity_code: "B2", completed: false },
    ]);
  });

  it("treats an older not_activity line as decided: not pending and never in Approve all", () => {
    const old = line(0, { match: match({ decision: "not_activity" }), link: link({ link_type: "not_activity", activity_code: null }) });
    assert.equal(lineState(old), "Not a PERT-CPM activity");
    assert.equal(!old.link && old.match?.decision === "pending", false); // the panel's "pending" test
    assert.deepEqual(proposedBatch([old, line(1, { match: match() })]), [
      { category: CIVIL, line_index: 1, link_type: "activity", activity_code: "A1", completed: false },
    ]);
  });

  it("reads the backend's answer and keeps only well-formed lines", () => {
    const parsed = parseLogbookLinks({
      logbook_id: LOGBOOK_ID, log_date: "2026-01-10", linkable: true, matched: true, match_threshold: 0.75,
      lines: [line(0, { match: match(), link: link() }), line(1, { match: { activity_code: 3 } }), { category: "x", line_index: "0", text: "bad" }],
      activities: [{ code: "A1", description: "Excavation", work_group: null, planned_start: "2026-01-05", planned_finish: "2026-01-14" }, { code: "Z" }],
    });
    assert.equal(parsed.lines.length, 1);
    assert.equal(parsed.lines[0].match.category, "proposed");
    assert.deepEqual(parsed.activities.map((item) => item.code), ["A1"]);
    assert.equal(parsed.matched, true);
    assert.equal(parseLogbookLinks({ logbook_id: LOGBOOK_ID, linkable: true }).matched, false);
    assert.equal(parseLogbookLinks({ linkable: true }), null);
  });

  it("reads the background matching's status and its reason", () => {
    const parse = (changes) => parseLogbookLinks({ logbook_id: LOGBOOK_ID, linkable: true, ...changes });
    assert.deepEqual([parse({ matching_status: "running" }).matching_status, parse({}).matching_status, parse({ matching_status: "x" }).matching_status], ["running", "idle", "idle"]);
    const failed = parse({ matching_status: "failed", matching_error: "Today's usage limit has been reached. Try again tomorrow." });
    assert.equal(failed.matching_error, "Today's usage limit has been reached. Try again tomorrow.");
    assert.equal(parse({ matching_status: "done", matching_error: "old" }).matching_error, null); // a reason only when failed
  });

  it("marks the lines whose batch failed (Match again redoes only those)", () => {
    const parsed = parseLogbookLinks({
      logbook_id: LOGBOOK_ID, linkable: true, matching_status: "failed",
      matching_error: "The service was too slow. Try again. 4 of 10 lines could not be matched; Match again redoes only those.",
      lines: [line(0, { match: match() }), line(1, { match_failed: true }), line(2, { match_failed: "yes" })],
    });
    assert.deepEqual(parsed.lines.map((item) => item.match_failed), [false, true, false]);
    assert.match(matchingView(parsed).error, /^The service was too slow\. Try again\. 4 of 10 lines could not be matched/);
    assert.equal(matchingView(parsed).button, "Match again");
    assert.equal(LINE_MATCH_FAILED, "The service could not match this line.");
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.match(panel, /\{line\.match_failed && !line\.link && <p className="pd-location-error">\{LINE_MATCH_FAILED\}<\/p>\}/);
  });

  it("shows running (with polling), done, failed with its reason and Match again", () => {
    const view = (matched, matching_status, matching_error = null) => matchingView({ matched, matching_status, matching_error });
    assert.deepEqual(view(false, "running"), { running: true, message: "Matching lines with the PERT-CPM…", error: "", button: "Match lines" });
    assert.deepEqual(view(true, "done"), { running: false, message: "", error: "", button: "Match again" });
    assert.deepEqual(view(false, "failed", "Today's usage limit has been reached. Try again tomorrow."), {
      running: false, message: "", error: "Today's usage limit has been reached. Try again tomorrow.", button: "Match again",
    });
    assert.match(view(false, "failed").error, /The matching service failed\. Try again/); // no reason given
    assert.deepEqual(view(false, "idle"), { running: false, message: "", error: "", button: "Match lines" });
    assert.equal(MATCHING_POLL_MS, 3000);
  });

  it("tells the site engineer after verifying that the lines are being matched", () => {
    assert.match(verifiedMessage("started"), /^Logbook verified\..*The service is matching its activity lines to the PERT-CPM below.*approve, change or reject/);
    assert.equal(verifiedMessage("not_needed"), "Logbook verified. It is now part of the project's monitoring data.");
    assert.equal(verifiedMessage(undefined), "Logbook verified. It is now part of the project's monitoring data.");
  });
});

describe("routes and the panel", () => {
  it("uses this app's server routes, with ID checks", () => {
    assert.equal(logbookMatchesUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/matches`);
    assert.equal(logbookRejectUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/matches/reject`);
    const matches = source("src/app/api/projects/[projectId]/logbooks/[logbookId]/matches/route.ts");
    assert.match(matches, /!isUuid\(projectId\) \|\| !isUuid\(logbookId\)/);
    assert.match(matches, /export async function POST\(/);
    assert.match(matches, /\/matches`, \{ method: "POST" \}\)/);
    const reject = source("src/app/api/projects/[projectId]/logbooks/[logbookId]/matches/reject/route.ts");
    assert.match(reject, /!isUuid\(projectId\) \|\| !isUuid\(logbookId\)/);
    assert.match(reject, /\/matches\/reject`/);
  });

  it("asks for no quantity, percent or completion: the actual progress comes only from the manager's SWA", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.doesNotMatch(panel, /percent/i);
    assert.equal((panel.match(/<input/g) ?? []).length, 1); // the activity field only
    assert.doesNotMatch(panel, /type="checkbox"|completedOf|setCompletions/);
    assert.doesNotMatch(panel, /pg-quantity|Quantity done|quantityOf|quantityInput/);
    assert.match(panel, /buildLinkBody\(line, \{ code: choice, completed: false \}\)/);
    assert.doesNotMatch(panel, /NOT_ACTIVITY|not_activity|Not a PERT-CPM activity/); // such lines are rejected instead
    const lib = source("src/lib/progress.ts");
    assert.doesNotMatch(lib, /checkAccomplishment|uses_quantity|recorded_percent|suggestMatches|autoMatch/);
  });

  it("never approves by itself: every change is a button the site engineer presses", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    // The one effect only reads the lines again while the matching runs (GET, every 3 s, stopped after).
    assert.equal((panel.match(/useEffect\(/g) ?? []).length, 1);
    const poll = panel.slice(panel.indexOf("useEffect("), panel.indexOf("}, [matching.running"));
    assert.match(poll, /if \(!matching\.running\) return;/);
    assert.match(poll, /requestJson<unknown>\(logbookLinksUrl\(projectId, links\.logbook_id\), \{ cache: "no-store" \}/);
    assert.match(poll, /window\.setInterval\(/);
    assert.match(poll, /MATCHING_POLL_MS\);\s*return \(\) => window\.clearInterval\(timer\);/);
    assert.doesNotMatch(poll, /method|json\(|send\(/);
    assert.match(panel, /onClick=\{\(\) => approve\(line\)\}/);
    assert.match(panel, /onClick=\{approveAll\}/);
    assert.match(panel, /onClick=\{\(\) => reject\(line\)\}/);
    assert.match(panel, /onClick=\{matchLines\}/);
    assert.equal((panel.match(/json\("PUT"/g) ?? []).length, 2); // approve one line, approve all proposed
  });

  it("offers Match lines when the AI has not matched the lines, Match again otherwise", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.match(panel, /\{!links\.matched && \(/);
    assert.match(panel, /matching\.button/);
    assert.match(panel, /"Match again"/);
    assert.match(source("src/components/LogbookReview.tsx"), /verifiedMessage\(response\.data\.line_matching\)/);
  });

  it("shows the matching's state to everyone, and keeps the dropdowns usable while it runs", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.match(panel, /\{matching\.message && <p className="pd-card-note" role="status">\{matching\.message\}<\/p>\}/);
    assert.doesNotMatch(panel, /matching\.error/); // the panel no longer shows the matching's error message
    assert.ok(panel.indexOf("matching.message &&") < panel.indexOf("{editing && ("), "shown outside the editing controls");
    // Only the match buttons wait for the run; the activity dropdown and Approve do not.
    assert.equal((panel.match(/disabled=\{busy !== "" \|\| matching\.running\}/g) ?? []).length, 2);
    assert.doesNotMatch(panel, /<select/); // one searchable field, no separate dropdown
    assert.match(panel, /<ActivityCombobox[\s\S]*?disabled=\{busy !== ""\}\r?\n\s*\/>/); // the field waits only for a save
    // Choices the site engineer made are kept when new proposals arrive.
    assert.match(panel, /useState<Record<string, string>>\(\{\}\)/);
    assert.match(panel, /send\(MATCHING, \[\], logbookMatchesUrl/);
  });

  it("picks the activity in one searchable field (combobox) with the same search and choice", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    const combo = panel.slice(panel.indexOf("function ActivityCombobox("));
    assert.match(combo, /role="combobox"/);
    assert.match(combo, /role="listbox"/);
    assert.match(combo, /role="option"/);
    assert.match(combo, /aria-activedescendant=/);
    assert.match(combo, /const matches = searchActivities\(activities, query\);/); // the same search as before
    assert.match(combo, /event\.key === "ArrowDown" \|\| event\.key === "ArrowUp"/);
    assert.match(combo, /event\.key === "Enter"/);
    assert.match(combo, /No matching activity/);
    assert.match(combo, /onChoose\(item\.code\)/); // a pick sets the same choice as the old dropdown
    assert.match(combo, /onChoose\(""\)/); // × clears it
    // The choice is still saved only with Approve / Save (no request in the field itself).
    assert.doesNotMatch(combo, /requestJson|send\(/);
  });
});

describe("an approved line", () => {
  it("is saved without a quantity", async () => {
    const { buildLinkBody } = await import("../../src/lib/progress.ts");
    const line = { category: "Civil/ Structural Works", line_index: 0 };
    assert.deepEqual(buildLinkBody(line, { code: "A1", completed: false }), { ...line, link_type: "activity", activity_code: "A1", completed: false });
  });
});


describe("searching the PERT-CPM activities", () => {
  const ACTIVITIES = [
    { code: "B.3", description: "Permits and Licenses" },
    { code: "9021a1", description: "Reinforcing Steel (Deformed), Grade 40" },
    { code: "9021a2", description: "Reinforcing Steel (Deformed), Grade 60" },
    { code: "10031d", description: "Ceiling (Metal Frame, Gypsum Board)" },
  ];
  const codes = (list) => list.map((item) => item.code);

  it("matches the code or every typed word of the description, ignoring case and spaces", () => {
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "")), ["B.3", "9021a1", "9021a2", "10031d"]);
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "  STEEL ")), ["9021a1", "9021a2"]);
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "steel 60")), ["9021a2"]);
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "9021")), ["9021a1", "9021a2"]);
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "gypsum ceiling")), ["10031d"]);
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "roof")), []);
  });

  it("keeps the chosen activity in the list so the dropdown still shows it", () => {
    assert.deepEqual(codes(searchActivities(ACTIVITIES, "steel", "B.3")), ["B.3", "9021a1", "9021a2"]);
  });
});
