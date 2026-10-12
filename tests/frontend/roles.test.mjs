import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { DASHBOARD_PATHS, dashboardPathFor, roleLabel } from "../../src/lib/roles.ts";

describe("role dashboards", () => {
  it("sends each role to its own dashboard", () => {
    assert.equal(dashboardPathFor("admin"), "/dashboard/admin");
    assert.equal(dashboardPathFor("site_engineer"), "/dashboard/site-engineer");
    assert.equal(dashboardPathFor("manager"), "/dashboard/manager");
    assert.equal(dashboardPathFor("contractor"), "/dashboard/contractor");
    assert.equal(dashboardPathFor("pending"), "/dashboard/pending");
  });

  it("gives every role a distinct dashboard", () => {
    const paths = Object.values(DASHBOARD_PATHS);
    assert.equal(new Set(paths).size, paths.length);
  });

  it("sends unknown or malformed roles to the sign-in page", () => {
    for (const value of ["superadmin", "Admin", "", null, undefined, 42, "__proto__", "constructor", "toString"]) {
      assert.equal(dashboardPathFor(value), "/");
    }
  });

  it("labels roles for display", () => {
    assert.equal(roleLabel("site_engineer"), "Site engineer");
    assert.equal(roleLabel("pending"), "Pending approval");
    assert.equal(roleLabel("hacker"), "Unknown role");
  });
});
