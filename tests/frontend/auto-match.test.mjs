import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  AUTO_MARGIN,
  AUTO_MIN_WORDS,
  AUTO_WORD_SCORE,
  autoMatch,
  batchLinks,
  initialDraft,
  lineKey,
  logbookLinksBatchUrl,
  NOT_ACTIVITY,
} from "../../src/lib/progress.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const LOGBOOK_ID = "22222222-2222-4222-8222-222222222222";
const GLOSSARY = [["conc.", "Concrete"], ["ftg.", "Footing"], ["CHB", "Concrete Hollow Block"]];
const CIVIL = "Civil/ Structural Works";

const excavation = { code: "A1", description: "Excavation for footings", unit: "cu.m.", quantity: 50, uses_quantity: true, recorded_percent: 40, planned_start: "2026-01-05", planned_finish: "2026-01-14" };
const pouring = { code: "B2", description: "Pouring of footing concrete", unit: null, quantity: null, uses_quantity: false, recorded_percent: 70, planned_start: "2026-01-15", planned_finish: "2026-01-19" };
const masonry = { code: "C3", description: "CHB laying of exterior walls", unit: "sq.m.", quantity: 200, uses_quantity: true, recorded_percent: 0, planned_start: "2026-01-20", planned_finish: "2026-02-10" };
const ACTIVITIES = [excavation, pouring, masonry];
const line = (index, text, link = null) => ({ category: CIVIL, line_index: index, text, link });
const savedLink = (changes = {}) => ({
  id: "33333333-3333-4333-8333-333333333333", link_type: "activity", activity_code: "A1", quantity: 10, unit: "cu.m.", percent: null, activity_missing: false,
  entered_by: "juan", entered_at: "2026-01-10T08:00:00Z", updated_by: "juan", updated_at: "2026-01-10T08:00:00Z", ...changes,
});

describe("automatic matching: thresholds", () => {
  it("uses the approved thresholds", () => {
    assert.deepEqual([AUTO_WORD_SCORE, AUTO_MIN_WORDS, AUTO_MARGIN], [0.75, 2, 0.2]);
  });

  it("is confident when exactly one activity code is in the line", () => {
    assert.deepEqual(autoMatch("A1 excavation, grid 1-4", ACTIVITIES, GLOSSARY), { code: "A1", reason: "activity code in the line" });
    assert.equal(autoMatch("A1 and B2 by the same crew", ACTIVITIES, GLOSSARY), null); // two codes: the engineer chooses
    assert.equal(autoMatch("a1 dug", ACTIVITIES, GLOSSARY), null); // codes are case-sensitive
  });

  it("is confident on a strong description match (glossary written out)", () => {
    // "pouring", "footing", "concrete": 3 of 3 words.
    assert.deepEqual(autoMatch("Pouring of conc. ftg. F-1", ACTIVITIES, GLOSSARY), { code: "B2", reason: "3 of the activity's words in the line" });
    // 2 of 2 words.
    assert.equal(autoMatch("Excavation of footings at grid C", ACTIVITIES, GLOSSARY)?.code, "A1");
  });

  it("leaves weak, one-word and close matches as suggestions only", () => {
    // 2 of 3 words (0.67) is below 0.75.
    assert.equal(autoMatch("Pouring concrete for slab", ACTIVITIES, GLOSSARY), null);
    // A one-word description: a full match but only one word.
    assert.equal(autoMatch("Formworks done", [{ code: "F1", description: "Formworks" }]), null);
    // Two activities match as well: not clearly ahead.
    const twins = [{ code: "W1", description: "Exterior wall plastering" }, { code: "W2", description: "Interior wall plastering" }];
    assert.equal(autoMatch("Exterior and interior wall plastering", twins), null);
    // Clearly ahead of the next (1.0 against 0.67): confident.
    assert.equal(autoMatch("Exterior wall plastering", twins)?.code, "W1");
    assert.equal(autoMatch("Housekeeping and hauling of debris", ACTIVITIES, GLOSSARY), null);
  });
});

describe("automatic matching: pre-selection (nothing saved)", () => {
  it("pre-selects a confident match with no accomplishment, marked auto", () => {
    assert.deepEqual(initialDraft(line(0, "A1 excavation of footings"), ACTIVITIES, GLOSSARY), { choice: "A1", value: "", auto: true });
  });

  it("leaves weak and missing matches not linked", () => {
    assert.deepEqual(initialDraft(line(0, "Pouring concrete for slab"), ACTIVITIES, GLOSSARY), { choice: "", value: "", auto: false });
    assert.deepEqual(initialDraft(line(0, "Housekeeping"), ACTIVITIES, GLOSSARY), { choice: "", value: "", auto: false });
  });

  it("never overrides a saved link", () => {
    assert.deepEqual(initialDraft(line(0, "B2 pouring", savedLink()), ACTIVITIES, GLOSSARY), { choice: "A1", value: "10", auto: false });
    assert.deepEqual(initialDraft(line(0, "A1 cleanup", savedLink({ link_type: "not_activity", activity_code: null, quantity: null })), ACTIVITIES, GLOSSARY), { choice: NOT_ACTIVITY, value: "", auto: false });
  });
});

describe("Save all matched lines", () => {
  const lines = [
    line(0, "A1 excavation"),        // auto-matched, quantity entered
    line(1, "Pouring of conc. ftg.") , // auto-matched, no accomplishment yet
    line(2, "C3 CHB laying"),        // auto-matched, invalid value
    line(3, "Housekeeping"),         // not linked
    line(4, "A1 more digging", savedLink({ quantity: 10 })), // saved, unchanged
    line(5, "Pouring by hand"),      // chosen by hand, percent entered
    line(6, "Rebar"),                // marked not an activity (saved one at a time)
  ];
  const drafts = {
    [lineKey(lines[0])]: { choice: "A1", value: "15", auto: true },
    [lineKey(lines[1])]: { choice: "B2", value: "", auto: true },
    [lineKey(lines[2])]: { choice: "C3", value: "lots", auto: true },
    [lineKey(lines[3])]: { choice: "", value: "", auto: false },
    [lineKey(lines[4])]: { choice: "A1", value: "10", auto: false },
    [lineKey(lines[5])]: { choice: "B2", value: "20", auto: false },
    [lineKey(lines[6])]: { choice: NOT_ACTIVITY, value: "", auto: false },
  };

  it("saves only lines with an activity and a valid accomplishment that changed", () => {
    const { links, incomplete } = batchLinks(lines, drafts, ACTIVITIES);
    assert.deepEqual(links, [
      { category: CIVIL, line_index: 0, link_type: "activity", activity_code: "A1", quantity: 15 },
      { category: CIVIL, line_index: 5, link_type: "activity", activity_code: "B2", percent: 20 },
    ]);
    assert.deepEqual(incomplete, [
      { key: lineKey(lines[1]), reason: "Enter the percent of the activity done that day." },
      { key: lineKey(lines[2]), reason: "Enter a number." },
    ]);
  });

  it("includes a corrected saved line and refuses what would pass 100%", () => {
    const corrected = { ...drafts, [lineKey(lines[4])]: { choice: "A1", value: "12", auto: false } };
    assert.equal(batchLinks(lines, corrected, ACTIVITIES).links.some((item) => item.line_index === 4 && item.quantity === 12), true);
    // A1 has 40% (20 of 50) recorded: 40 more cu.m. would reach 120%.
    const tooMuch = { ...drafts, [lineKey(lines[0])]: { choice: "A1", value: "40", auto: true } };
    const result = batchLinks(lines, tooMuch, ACTIVITIES);
    assert.equal(result.links.some((item) => item.line_index === 0), false);
    assert.match(result.incomplete[0].reason, /would reach 120%/);
  });

  it("sends the batch to this app's route, after a click only", () => {
    assert.equal(logbookLinksBatchUrl(PROJECT_ID, LOGBOOK_ID), `/api/projects/${PROJECT_ID}/logbooks/${LOGBOOK_ID}/links/batch`);
    const route = source("src/app/api/projects/[projectId]/logbooks/[logbookId]/links/batch/route.ts");
    assert.match(route, /if \(!isUuid\(projectId\) \|\| !isUuid\(logbookId\)\)/);
    assert.match(route, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/logbooks\/\$\{logbookId\}\/links\/batch`, \{\s*method: "PUT"/);
    const panel = source("src/components/LogbookActivityLinks.tsx");
    assert.match(panel, /logbookLinksBatchUrl\(projectId, links\.logbook_id\), \{ method: "PUT", headers: \{ "Content-Type": "application\/json" \}, body: JSON\.stringify\(\{ links: batch\.links \}\) \}/);
    assert.match(panel, /disabled=\{busy !== "" \|\| batch\.links\.length === 0\}/);
    // Pre-selected drafts come from initialDraft; the auto note is shown to the editing engineer only.
    assert.match(panel, /initialDraft\(line, links\.activities, links\.glossary\)/);
    assert.match(panel, /const autoMatched = editing && draft\.auto && !line\.link;/);
    assert.match(panel, /auto-matched to \{draft\.choice\}, not saved yet/);
    // Choosing by hand ends the automatic pre-selection.
    assert.match(panel, /const auto = "choice" in change \? \{ auto: false \} : \{\};/);
  });
});
