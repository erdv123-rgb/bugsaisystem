import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { readFileSync } from "node:fs";

import { NAV_ITEMS, isNavItemActive, navItemsFor } from "../../src/lib/navigation.ts";
import { canOpenProjects } from "../../src/lib/roles.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const item = (label) => NAV_ITEMS.find((entry) => entry.label === label);
const labels = (role) => navItemsFor(role).map((entry) => entry.label);

describe("header navigation", () => {
  it("has Home, Forms and Projects in order; Profile is in the account area, not the list", () => {
    assert.deepEqual(NAV_ITEMS.map((entry) => entry.label), ["Home", "Forms", "Projects", "Profile"]);
    assert.equal(item("Profile").hidden, true);
    assert.equal(item("Profile").href, "/dashboard/profile");
    assert.equal(item("Profile").roles, undefined); // every role
    for (const role of ["admin", "manager", "site_engineer", "contractor", "pending"]) assert.ok(!labels(role).includes("Profile"), role);
    const header = source("src/components/Header.tsx");
    assert.match(header, /<div className="sb-footer">\s*<p className="sb-group-label">Account<\/p>\s*\{PROFILE_ITEM\.href && \(/); // beside Sign out
    assert.match(header, /<Link className="site-profile sb-card" href="\/dashboard\/profile"/);
  });

  it("marks Profile, not Home, active on the profile page", () => {
    assert.equal(isNavItemActive("/dashboard/profile", item("Profile")), true);
    assert.equal(isNavItemActive("/dashboard/profile", item("Home")), false);
  });

  it("keeps Forms out of the sidebar while its pages stay", () => {
    assert.equal(item("Forms").hidden, true);
    assert.equal(item("Forms").href, "/dashboard/forms");
  });

  it("hides Projects from the admin (accounts and security only) and from pending users", () => {
    for (const role of ["manager", "site_engineer", "contractor"]) {
      assert.deepEqual(labels(role), ["Home", "Projects"], role);
      assert.equal(canOpenProjects(role), true, role);
    }
    for (const role of ["admin", "pending", null]) assert.deepEqual(labels(role), ["Home"], String(role));
    assert.equal(canOpenProjects("admin"), false);
    // The Projects item lists exactly the roles of canOpenProjects.
    assert.deepEqual(item("Projects").roles.filter(canOpenProjects), item("Projects").roles);
    assert.match(source("src/app/dashboard/layout.tsx"), /<Header role=\{user\?\.role \?\? null\} username=\{user\?\.username \?\? null\} \/>/);
    assert.match(source("src/components/Header.tsx"), /\{navItemsFor\(role\)\.map\(/);
  });

  it("sends the admin away from every project page", () => {
    for (const path of [
      "src/app/dashboard/projects/[projectId]/page.tsx", "src/app/dashboard/projects/[projectId]/logbooks/page.tsx",
      "src/app/dashboard/projects/[projectId]/logbooks/[logbookId]/page.tsx", "src/app/dashboard/projects/assign/page.tsx",
    ]) assert.match(source(path), /if \(!canOpenProjects\(user\.role\)\) redirect\("\/dashboard"\);/, path);
  });

  it("sends Home to /dashboard, which redirects to the user's own role dashboard", () => {
    assert.equal(item("Home").href, "/dashboard");
  });

  it("sends Projects to the project assignment page", () => {
    assert.equal(item("Projects").href, "/dashboard/projects/assign");
  });

  it("marks Projects, not Home, active on the project assignment page", () => {
    assert.equal(isNavItemActive("/dashboard/projects/assign", item("Projects")), true);
    assert.equal(isNavItemActive("/dashboard/projects/assign", item("Home")), false);
  });

  it("marks Home active on every dashboard page", () => {
    for (const path of ["/dashboard", "/dashboard/admin", "/dashboard/site-engineer", "/dashboard/manager", "/dashboard/contractor", "/dashboard/pending"]) {
      assert.equal(isNavItemActive(path, item("Home")), true, path);
      assert.equal(isNavItemActive(path, item("Projects")), false, path);    }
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
    assert.equal(isNavItemActive(null, item("Home")), false);  });
});
