import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { verifiedMessage } from "../../src/lib/daily-logbooks.ts";
import {
  buildLinkBody,
  formatConfidence,
  initialChoice,
  lineBody,
  lineState,
  logbookMatchesUrl,
  logbookRejectUrl,
  NOT_ACTIVITY,
  parseLogbookLinks,
  proposedBatch,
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
    assert.equal(initialChoice(line(0, { link: link({ link_type: "not_activity", activity_code: null }) })), NOT_ACTIVITY);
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
    assert.equal(lineState(line(0, { link: link({ link_type: "not_activity", activity_code: null }) })), "Not a PERT-CPM activity");
    assert.equal(lineState(line(0)), "Not matched yet");
    assert.equal(formatConfidence(0.745), "75%");
  });

  it("builds request bodies without any quantity or percent", () => {
    const target = { category: CIVIL, line_index: 2 };
    assert.deepEqual(buildLinkBody(target, { kind: "activity", code: "A1", completed: true }), { ...target, link_type: "activity", activity_code: "A1", completed: true });
    assert.deepEqual(buildLinkBody(target, { kind: "not_activity" }), { ...target, link_type: "not_activity" });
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

  it("tells the site engineer after verifying whether the lines were matched", () => {
    assert.match(verifiedMessage("matched"), /^Logbook verified\..*The AI matched its activity lines.*approve, change or reject/);
    assert.match(verifiedMessage("unavailable"), /could not match its activity lines right now: use "Match lines"/);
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

  it("has no quantity or percent inputs: nothing is typed in", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.doesNotMatch(panel, /inputMode|type="number"|Done that day|quantity|percent/i);
    assert.equal((panel.match(/<input /g) ?? []).length, 1); // only the completion checkbox
    assert.match(panel, /<input type="checkbox"/);
    assert.match(panel, /line\.states_completion && choice !== "" && choice !== NOT_ACTIVITY/); // only when the line says so
    const lib = source("src/lib/progress.ts");
    assert.doesNotMatch(lib, /checkAccomplishment|uses_quantity|recorded_percent|suggestMatches|autoMatch/);
  });

  it("never approves by itself: every change is a button the site engineer presses", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.doesNotMatch(panel, /useEffect/);
    assert.match(panel, /onClick=\{\(\) => approve\(line\)\}/);
    assert.match(panel, /onClick=\{approveAll\}/);
    assert.match(panel, /onClick=\{\(\) => reject\(line\)\}/);
    assert.match(panel, /onClick=\{matchLines\}/);
    assert.equal((panel.match(/json\("PUT"/g) ?? []).length, 2); // approve one line, approve all proposed
  });

  it("offers Match lines when the AI has not matched the lines, Match again otherwise", () => {
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.match(panel, /\{!links\.matched && \(/);
    assert.match(panel, /"Match lines"/);
    assert.match(panel, /"Match again"/);
    assert.match(source("src/components/LogbookReview.tsx"), /verifiedMessage\(response\.data\.line_matching\)/);
  });
});
