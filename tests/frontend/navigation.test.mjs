import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { NAV_ITEMS, isNavItemActive } from "../../src/lib/navigation.ts";

const item = (label) => NAV_ITEMS.find((entry) => entry.label === label);

describe("header navigation", () => {
  it("has Home, Forms, Projects and Profile in order", () => {
    assert.deepEqual(NAV_ITEMS.map((entry) => entry.label), ["Home", "Forms", "Projects", "Profile"]);
  });

  it("sends Home to /dashboard, which redirects to the user's own role dashboard", () => {
    assert.equal(item("Home").href, "/dashboard");
  });

  it("sends Projects to the project assignment page", () => {
    assert.equal(item("Projects").href, "/dashboard/projects/assign");
  });

  it("marks Profile as not available yet (no fake link)", () => {
    assert.equal(item("Profile").href, null);
  });

  it("marks Projects, not Home, active on the project assignment page", () => {
    assert.equal(isNavItemActive("/dashboard/projects/assign", item("Projects")), true);
    assert.equal(isNavItemActive("/dashboard/projects/assign", item("Home")), false);
  });

  it("marks Home active on every dashboard page", () => {
    for (const path of ["/dashboard", "/dashboard/admin", "/dashboard/site-engineer", "/dashboard/manager", "/dashboard/contractor", "/dashboard/pending"]) {
      assert.equal(isNavItemActive(path, item("Home")), true, path);
      assert.equal(isNavItemActive(path, item("Projects")), false, path);
      assert.equal(isNavItemActive(path, item("Profile")), false, path);
    }
  });

  it("marks Forms, not Home, active on the form pages", () => {
    for (const path of ["/dashboard/forms", "/dashboard/forms/swa", "/dashboard/forms/pert-cpm"]) {
      assert.equal(isNavItemActive(path, item("Forms")), true, path);
      assert.equal(isNavItemActive(path, item("Home")), false, path);
    }
  });

  it("does not match look-alike paths", () => {
    assert.equal(isNavItemActive("/dashboards", item("Home")), false);
    assert.equal(isNavItemActive("/", item("Home")), false);
    assert.equal(isNavItemActive(null, item("Home")), false);
    assert.equal(isNavItemActive("/profile/settings", item("Profile")), true);
  });
});
