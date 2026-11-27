import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  cleanDisplayName,
  formatDay,
  formatMoment,
  initialsOf,
  parseProfile,
  passwordChangeProblem,
  signInMethod,
} from "../../src/lib/profile.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

describe("profile page helpers", () => {
  it("reads the backend's profile", () => {
    const profile = parseProfile({
      username: "erica", name: "Erica D", email: "e@example.com", role: "manager", has_password: true, google_linked: false,
      created_at: "2026-11-01T02:00:00Z", last_login_at: null,
    });
    assert.equal(profile.username, "erica");
    assert.equal(profile.has_password, true);
    assert.equal(profile.last_login_at, null);
    assert.equal(parseProfile(null), null);
    assert.equal(parseProfile({ role: "manager" }), null);
  });

  it("uses initials for the avatar", () => {
    assert.equal(initialsOf("Erica Del Carmen", "erica"), "ED");
    assert.equal(initialsOf("Erica", "erica"), "ER");
    assert.equal(initialsOf(null, "jdoe"), "JD");
    assert.equal(initialsOf("  ", ""), "?");
  });

  it("names the sign-in method", () => {
    assert.equal(signInMethod({ has_password: true, google_linked: true }), "Google and password");
    assert.equal(signInMethod({ has_password: false, google_linked: true }), "Google");
    assert.equal(signInMethod({ has_password: true, google_linked: false }), "Password");
  });

  it("shows times in Manila", () => {
    assert.equal(formatMoment("2026-11-26T16:30:00Z"), "Nov 27, 2026, 00:30");
    assert.equal(formatDay("2026-11-26T16:30:00Z"), "Nov 27, 2026");
    assert.equal(formatMoment(null), "");
    assert.equal(formatDay("not a date"), "");
  });

  it("checks the new password like the backend (10-256 characters)", () => {
    assert.equal(passwordChangeProblem("", "a-long-password", "a-long-password"), "Enter your current password.");
    assert.match(passwordChangeProblem("old-password", "short", "short"), /at least 10/);
    assert.match(passwordChangeProblem("old-password", "x".repeat(257), "x".repeat(257)), /at most 256/);
    assert.equal(passwordChangeProblem("old-password", "a-long-password", "another-one-1"), "The new passwords do not match.");
    assert.match(passwordChangeProblem("same-password", "same-password", "same-password"), /different/);
    assert.equal(passwordChangeProblem("old-password", "a-long-password", "a-long-password"), "");
  });

  it("cleans the display name like the backend", () => {
    assert.deepEqual(cleanDisplayName("  Erica   Del Carmen "), { ok: true, name: "Erica Del Carmen" });
    assert.equal(cleanDisplayName("   ").ok, false);
    assert.equal(cleanDisplayName("x".repeat(101)).ok, false);
  });
});

describe("profile page and routes", () => {
  it("has its own route for every signed-in role, with projects only for project roles", () => {
    const page = source("src/app/dashboard/profile/page.tsx");
    assert.match(page, /if \(!user\) redirect\("\/"\);/);
    assert.doesNotMatch(page, /canOpenProjects\(user\.role\)\) redirect/); // every role may open it
    assert.match(page, /canOpenProjects\(user\.role\) \? loadMyProjects\(\) : null/);
  });

  it("edits only the display name; the username, email and role are read-only", () => {
    const view = source("src/components/ProfileView.tsx");
    assert.match(view, /json\("PATCH", \{ name: cleaned\.name \}\)/);
    assert.doesNotMatch(view, /role:|email:|username:/);
    const route = source("src/app/api/auth/profile/route.ts");
    assert.match(route, /body: JSON\.stringify\(\{ name: body\.name \}\)/); // only the name is forwarded
  });

  it("changes the password with the current one and keeps this browser signed in", () => {
    const route = source("src/app/api/auth/change-password/route.ts");
    assert.match(route, /proxyToBackend\("\/api\/v1\/auth\/change-password"/);
    assert.match(route, /current_password: body\.current_password/);
    assert.match(route, /cookies\(\)\)\.set\(SESSION_COOKIE, data\.access_token, sessionCookieOptions\(request, data\.expires_in\)\)/);
    const view = source("src/components/ProfileView.tsx");
    assert.match(view, /autoComplete="current-password"/);
    assert.match(view, /passwordChangeProblem\(current, next, confirmation\)/);
  });

  it("hides the Projects card when there are none, and has Log out", () => {
    const view = source("src/components/ProfileView.tsx");
    assert.match(view, /\{\(projects\.length > 0 \|\| projectsError\) && \(/);
    assert.match(view, /requestJson\("\/api\/auth\/logout", \{ method: "POST" \}/);
  });
});
