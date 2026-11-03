import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  actionLabel,
  auditQuery,
  browserName,
  entrySummary,
  hasNextPage,
  manilaDateTime,
  pageSummary,
  secondsLeftText,
} from "../../src/lib/admin-security.ts";
import { AUTH_ERROR_MESSAGES, authErrorMessage } from "../../src/lib/auth-errors.ts";
import { clientIpFrom, clientUserAgent } from "../../src/lib/client-ip.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

describe("the client IP sent to the backend", () => {
  it("is the right-most X-Forwarded-For entry (the one added by the nearest proxy)", () => {
    assert.equal(clientIpFrom("203.0.113.7", null), "203.0.113.7");
    assert.equal(clientIpFrom("1.2.3.4, 198.51.100.2", null), "198.51.100.2");
    assert.equal(clientIpFrom("::ffff:10.0.0.5", null), "10.0.0.5");
    assert.equal(clientIpFrom("2001:db8::1", null), "2001:db8::1");
  });

  it("ignores anything that is not an IP address", () => {
    assert.equal(clientIpFrom("not-an-ip", "192.0.2.1"), "192.0.2.1");
    assert.equal(clientIpFrom("<script>", null), null);
    assert.equal(clientIpFrom(null, null), null);
    assert.equal(clientUserAgent("  "), null);
    assert.equal(clientUserAgent("x".repeat(300)).length, 255);
  });

  it("is forwarded with every backend request, and sign-out ends the session on the backend", () => {
    const backend = source("src/lib/backend.ts");
    assert.match(backend, /headers\.set\("X-Client-IP", ip\)/);
    assert.equal(backend.match(/await setClientHeaders\(headers\);/g).length, 2);
    assert.match(source("src/app/api/auth/logout/route.ts"), /proxyToBackend\("\/api\/v1\/auth\/logout", \{ method: "POST" \}\)/);
  });
});

describe("the security panel", () => {
  it("passes only the known audit filters", () => {
    assert.equal(auditQuery(new URLSearchParams("user=ana&action=login_failed&evil=1&page=2")), "?user=ana&action=login_failed&page=2");
    assert.equal(auditQuery(new URLSearchParams("")), "");
    assert.equal(
      auditQuery({ user: " juan ", action: "", date_from: "2026-11-01", date_to: "", page: 3 }),
      "?user=juan&date_from=2026-11-01&page=3&page_size=25",
    );
  });

  it("pages the audit log", () => {
    assert.equal(pageSummary(2, 25, 60), "Page 2 of 3 (60 entries)");
    assert.equal(pageSummary(1, 25, 0), "Page 1 of 1 (0 entries)");
    assert.equal(hasNextPage(2, 25, 60), true);
    assert.equal(hasNextPage(3, 25, 60), false);
    // 30 entries at the panel's 25 per page: Next on page 1 only, Previous on page 2 only.
    assert.equal(pageSummary(1, 25, 30), "Page 1 of 2 (30 entries)");
    assert.equal(hasNextPage(1, 25, 30), true);
    assert.equal(hasNextPage(2, 25, 30), false);
    assert.equal(hasNextPage(1, 25, 16), false); // 16 entries: one page, both buttons disabled
    const panel = source("src/components/AdminSecurity.tsx");
    assert.match(panel, /disabled=\{filters\.page <= 1\} onClick=\{\(\) => setFilters\(\{ \.\.\.filters, page: filters\.page - 1 \}\)\}>Previous/);
    assert.match(panel, /disabled=\{!hasNextPage\(audit\.page, audit\.page_size, audit\.total\)\} onClick=\{\(\) => setFilters\(\{ \.\.\.filters, page: filters\.page \+ 1 \}\)\}>Next/);
    assert.equal(auditQuery({ user: "", action: "", date_from: "", date_to: "", page: 2 }), "?page=2&page_size=25");
  });

  it("shows times in Manila and readable actions and targets", () => {
    assert.equal(manilaDateTime("2026-11-03T16:30:05Z"), "2026-11-04 00:30:05");
    assert.equal(actionLabel("pert_cpm_reimported"), "PERT-CPM re-imported");
    assert.equal(actionLabel("something_new"), "something new");
    const entry = (action, fields) => ({ id: "1", created_at: "", actor: "maria", actor_role: "admin", ip_address: null, action, target_type: null, target_id: null, details: null, ...fields });
    assert.equal(entrySummary(entry("login_failed", { actor: "ana", details: { method: "password", reason: "wrong_password" } })), "wrong password");
    assert.equal(entrySummary(entry("role_changed", { target_type: "user", target_id: "ana", details: { from: "pending", to: "manager" } })), "ana: pending → manager");
    assert.equal(entrySummary(entry("members_changed", { details: { project_code: "PRJ-1", added: "juan" } })), "PRJ-1 · added juan");
    assert.equal(entrySummary(entry("login_success", { details: { method: "google" } })), "via google");
    assert.equal(browserName("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"), "Chrome on Windows");
    assert.equal(browserName(null), "—");
    assert.equal(secondsLeftText(1), "1 second");
  });

  it("is on the admin dashboard and calls only admin routes", () => {
    assert.match(source("src/app/dashboard/admin/page.tsx"), /<AdminSecurity \/>/);
    const panel = source("src/components/AdminSecurity.tsx");
    for (const route of ["/api/admin/security/failed-logins", "/api/admin/security/locked", "/api/admin/sessions", "/api/admin/audit"]) {
      assert.ok(panel.includes(route), route);
    }
    assert.match(panel, /\/unlock`/);
    assert.match(panel, /\/revoke`/);
    assert.match(panel, /\{!session\.current && \(/); // one's own session ends with Sign out
  });

  it("explains a locked account or too many attempts after Google sign-in", () => {
    assert.equal(authErrorMessage("account_locked"), AUTH_ERROR_MESSAGES.account_locked);
    assert.match(AUTH_ERROR_MESSAGES.account_locked, /temporarily locked/);
    assert.match(authErrorMessage("too_many_attempts"), /Too many sign-in attempts/);
  });
});
