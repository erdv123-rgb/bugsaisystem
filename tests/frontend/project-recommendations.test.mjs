import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { canRequestRecommendations, insufficientDataMessage, parseRecommendations, priorityLabel, recommendationsUrl } from "../../src/lib/recommendations.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const FACTS = [
  { id: "S1", source: "schedule", label: "Planned schedule (project dates)", text: "… This is calendar time only, not actual progress." },
  { id: "W1", source: "weather", label: "Forecast 2026-10-10", text: "Forecast for 2026-10-10: Slight rain, rain 25.4 mm." },
];
const MISSING = [{ key: "daily_logbook", label: "Daily Log Book entries", reason: "No OCR yet.", integration_needed: "OCR pipeline." }];
const OK = {
  status: "ok", generated_at: "2026-10-10T06:00:00Z", model: "gemini-flash-latest", reused: false,
  recommendations: [{ title: "Plan indoor work", recommendation: "Consider…", category: "weather", priority: "high", basis: ["W1"] }],
  withheld: 1, limitations: ["Needs activity data."], facts: FACTS, missing_data: MISSING, weather_status: "ok", disclaimer: "Decision support only.",
};

describe("AI construction recommendations (backend answer)", () => {
  it("keeps grounded recommendations, the data used and the missing data", () => {
    const result = parseRecommendations(OK);
    assert.equal(result.status, "ok");
    assert.equal(result.recommendations.length, 1);
    assert.equal(result.withheld, 1);
    assert.deepEqual(result.facts.map((fact) => fact.id), ["S1", "W1"]);
    assert.equal(result.missing_data[0].key, "daily_logbook");
  });

  it("drops any recommendation that cites no data or data that was not sent", () => {
    const result = parseRecommendations({
      ...OK,
      recommendations: [
        { title: "A", recommendation: "a", category: "weather", priority: "high", basis: [] },
        { title: "B", recommendation: "b", category: "weather", priority: "high", basis: ["C9"] },
        { title: "C", recommendation: "c", category: "weather", priority: "urgent", basis: ["W1"] },
        { title: "D", recommendation: "d", category: "weather", priority: "low", basis: ["S1", "W1"] },
      ],
    });
    assert.deepEqual(result.recommendations.map((item) => item.title), ["D"]);
  });

  it("passes on 'insufficient data' and rejects unexpected answers", () => {
    const none = parseRecommendations({ status: "insufficient-data", facts: FACTS, missing_data: MISSING, weather_status: "no-coordinates" });
    assert.equal(none.status, "insufficient-data");
    assert.deepEqual(none.recommendations, []);
    for (const odd of [null, {}, { status: "ok" }, { ...OK, facts: null }, "text"]) assert.equal(parseRecommendations(odd), null);
  });

  it("explains why nothing could be generated", () => {
    assert.match(insufficientDataMessage("no-coordinates"), /no map location/);
    assert.match(insufficientDataMessage("unavailable"), /forecast could not be loaded/);
    assert.equal(priorityLabel("high"), "High priority");
  });

  it("is offered to admins, managers and site engineers only (the backend checks again)", () => {
    assert.equal(canRequestRecommendations("admin"), false); // accounts and security only
    assert.equal(canRequestRecommendations("manager"), true);
    assert.equal(canRequestRecommendations("site_engineer"), true);
    assert.equal(canRequestRecommendations("contractor"), false);
    assert.equal(canRequestRecommendations("pending"), false);
  });
});

describe("AI construction recommendations (page wiring)", () => {
  it("is generated on request through this app's server route", () => {
    assert.equal(recommendationsUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/recommendations`);
    const route = source("src/app/api/projects/[projectId]/recommendations/route.ts");
    assert.match(route, /if \(!isUuid\(projectId\)\)/);
    assert.match(route, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/recommendations`, \{ method: "POST" \}/);
    const card = source("src/components/ProjectRecommendations.tsx");
    assert.match(card, /requestJson<unknown>\(recommendationsUrl\(projectId\), \{ method: "POST" \}/);
    assert.match(card, /onClick=\{generate\}/);
  });

  it("shows what each recommendation is based on, the data used and the data that is missing", () => {
    const card = source("src/components/ProjectRecommendations.tsx");
    assert.match(card, /Based on: \{item\.basis\.map/);
    assert.match(card, /Data used \(\{result\.facts\.length\}\)/);
    assert.match(card, /Not used, because this project data is not stored in the system yet:/);
    assert.match(card, /could not be traced to the project data/);
    assert.match(card, /Nothing is changed automatically\./);
  });

  it("appears on the project page for the roles that may ask", () => {
    const page = source("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.match(page, /\{canRequestRecommendations\(user\.role\) && <ProjectRecommendations projectId=\{project\.id\} \/>\}/);
  });

  it("leaves document Q&A where it was (admin only) and does not use it for recommendations", () => {
    assert.match(source("src/app/dashboard/admin/page.tsx"), /DocumentWorkspace/);
    for (const page of ["site-engineer", "manager", "contractor", "pending"]) {
      assert.doesNotMatch(source(`src/app/dashboard/${page}/page.tsx`), /DocumentWorkspace/);
    }
    assert.doesNotMatch(source("src/components/ProjectRecommendations.tsx"), /\/api\/query/);
  });
});
