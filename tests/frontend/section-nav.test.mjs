import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { projectNavGroups, projectPagePath, projectSectionPath, resolveSection, SECTION_ALIASES, sectionForPath } from "../../src/lib/section-nav.ts";

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT = "11111111-1111-4111-8111-111111111111";
const all = { swa: true, memoranda: true, reports: true, siteLogs: true };
const none = { swa: false, memoranda: false, reports: false, siteLogs: false };
const shape = (groups) => groups.map((group) => [group.label, group.items.map((item) => item.label)]);

describe("the project sidebar", () => {
  it("has the main items, DOCUMENTS and REPORTS, as in the design", () => {
    assert.deepEqual(shape(projectNavGroups(all)), [
      [null, ["Overview", "Progress", "Weather & map", "Site logs"]],
      ["Documents", ["PERT-CPM", "Monthly SWA", "Revisions"]],
      ["Reports", ["Memoranda", "Weekly & monthly"]],
    ]);
  });

  it("shows only what the role may use, and leaves out an empty group", () => {
    // The contractor: no logbooks, SWA, memoranda or reports.
    assert.deepEqual(shape(projectNavGroups(none)), [
      [null, ["Overview", "Progress", "Weather & map"]],
      ["Documents", ["PERT-CPM", "Revisions"]],
    ]);
  });

  it("gives every section its own URL (?section=<id>; Overview is the page itself)", () => {
    assert.equal(projectSectionPath(PROJECT, "overview"), `/dashboard/projects/${PROJECT}`);
    assert.equal(projectSectionPath(PROJECT, "progress"), `/dashboard/projects/${PROJECT}?section=progress`);
    assert.equal(projectSectionPath(PROJECT, "site-logs"), `/dashboard/projects/${PROJECT}?section=site-logs`);
    const sidebar = read("src/components/ProjectSidebar.tsx");
    assert.match(sidebar, /<Link href=\{projectSectionPath\(projectId, item\.id\)\}/);
    assert.match(sidebar, /onClick=\{close\}>/); // a tap closes the drawer
    assert.doesNotMatch(sidebar, /scrollIntoView|IntersectionObserver/); // no more scrolling between sections
    assert.match(sidebar, /if \(section !== null\) window\.scrollTo\(\{ top: 0 \}\);/); // a new section starts at the top
  });

  it("opens only sections the role sees: an unknown or hidden section (also typed) shows Overview", () => {
    const contractor = projectNavGroups(none);
    const manager = projectNavGroups(all);
    assert.equal(resolveSection(undefined, manager), "overview");
    assert.equal(resolveSection("progress", contractor), "progress");
    assert.equal(resolveSection("swa", manager), "swa");
    for (const hidden of ["swa", "site-logs", "memoranda", "reports"]) assert.equal(resolveSection(hidden, contractor), "overview", hidden);
    assert.equal(resolveSection("nonsense", manager), "overview");
    assert.equal(resolveSection("constructor", manager), "overview");
    assert.equal(resolveSection(["reports", "swa"], manager), "reports");
    // Old anchors still open their section.
    for (const [alias, id] of Object.entries(SECTION_ALIASES)) assert.equal(resolveSection(alias, manager), id);
  });

  it("renders ONE section at a time and loads only its data", () => {
    const page = read("src/app/dashboard/projects/[projectId]/page.tsx");
    for (const group of projectNavGroups(all)) for (const { id } of group.items) {
      assert.match(page, new RegExp(`\{section === "${id}" && `), id);
      assert.match(page, new RegExp(`id="${id}"`), id);
    }
    // Nothing heavy is loaded before the section is chosen: each loader sits in its section.
    const main = page.slice(page.indexOf("export default async function ProjectPage"), page.indexOf("type Project = ProjectDetail;"));
    assert.doesNotMatch(main, /loadProjectWeather|loadProgressSheet|loadProjectLogbooks|loadProjectRevisions|loadProjectMemoranda|loadWeeklyReports|loadMonthlyReports/);
    // Overview: the header and the details card only; the PERT-CPM baseline is its own section.
    const overview = page.slice(page.indexOf("function OverviewSection"), page.indexOf("async function ProgressSection"));
    assert.doesNotMatch(overview, /PertCpmViewer/);
    assert.match(page, /\{section === "pert-cpm" && \(\s*<section id="pert-cpm"/);
    // The same role rules in the sidebar and the page.
    assert.match(page, /const groups = projectGroupsFor\(user\.role\);/);
    assert.match(read("src/app/dashboard/projects/[projectId]/layout.tsx"), /const groups = projectGroupsFor\(user\.role\);/);
  });

  it("keeps each section within the content area (wide tables scroll inside their own box)", () => {
    const css = read("src/styles/dashboards/project-detail.css");
    assert.match(css, /\.pd \{ grid-template-columns: minmax\(0, 1fr\); \}/);
    assert.match(css, /\.pd > \* \{ min-width: 0; \}/);
  });

  it("sends old #section links to their section", () => {
    const redirect = read("src/components/SectionHashRedirect.tsx");
    assert.match(redirect, /router\.replace\(projectSectionPath\(projectId, hash\)\)/);
    assert.match(redirect, /searchParams\.has\("section"\)/);
    assert.match(read("src/app/dashboard/projects/[projectId]/page.tsx"), /<SectionHashRedirect projectId=\{project\.id\} \/>/);
    for (const [path, section] of [["swa/[uploadId]/page.tsx", "swa"], ["weekly-reports/[reportId]/page.tsx", "reports"], ["monthly-reports/[reportId]/page.tsx", "reports"], ["logbooks/page.tsx", "site-logs"]]) {
      const code = read(`src/app/dashboard/projects/[projectId]/${path}`);
      assert.ok(code.includes(`?section=${section}`), path);
      assert.doesNotMatch(code, /projects\/\$\{[^}]+\}#/, path);
    }
  });

  it("marks the item a project sub-page belongs to", () => {
    const at = (sub) => sectionForPath(`${projectPagePath(PROJECT)}${sub}`, PROJECT);
    assert.equal(at(""), null); // the project page marks the section being read instead
    assert.equal(at("/logbooks"), "site-logs");
    assert.equal(at("/logbooks/22222222-2222-4222-8222-222222222222"), "site-logs");
    assert.equal(at("/schedule"), "pert-cpm");
    assert.equal(at("/activities"), "pert-cpm");
    assert.equal(at("/swa/33333333-3333-4333-8333-333333333333"), "swa");
    assert.equal(at("/weekly-reports/x"), "reports");
    assert.equal(at("/monthly-reports/x"), "reports");
    assert.equal(sectionForPath("/dashboard/projects/another/logbooks", PROJECT), null);
    assert.equal(sectionForPath(null, PROJECT), null);
  });

  it("replaces the old section bar and the shared sidebar on project pages (one navigation)", () => {
    const page = read("src/app/dashboard/projects/[projectId]/page.tsx");
    assert.doesNotMatch(page, /ProjectSectionNav|pd-back-row|Back to Home/);
    const layout = read("src/app/dashboard/projects/[projectId]/layout.tsx");
    assert.match(layout, /<div className="project-frame">/);
    assert.match(layout, /<ProjectSidebar/);
    // The same role rules as before (one place: lib/project-sections.ts).
    const rules = read("src/lib/project-sections.ts");
    for (const rule of ["canUploadSwa(role)", "canViewMemoranda(role)", "canViewLogbooks(role)", "canViewWeeklyReports(role)", "canViewMonthlyReports(role)"]) {
      assert.ok(rules.includes(rule), rule);
    }
    assert.ok(layout.includes("canDeleteProjects(user.role)"));
    assert.match(read("src/styles/header.css"), /\.app-frame:has\(\.project-frame\) > \.site-header/);
  });

  it("is always shown on wide screens and a drawer with a menu button and overlay on phones", () => {
    const sidebar = read("src/components/ProjectSidebar.tsx");
    assert.match(sidebar, /const WIDE_QUERY = "\(min-width: 1024px\)";/);
    assert.match(sidebar, /className="psb-menu sb-menu"/);
    assert.match(sidebar, /\{open && <div className="psb-backdrop sb-backdrop no-print" onClick=\{close\}/);
    assert.match(sidebar, /inert=\{!open && !wide\}/);
    assert.match(sidebar, /<Link className="sb-back" href="\/dashboard" onClick=\{close\}>/); // All projects
    const shared = read("src/styles/sidebar.css");
    assert.match(shared, /--sb-active-bg: var\(--brand-yellow\);/);
    assert.match(shared, /--sb-active-ink: var\(--brand-dark\);/);
    assert.match(shared, /\.sb-link\.is-active,[\s\S]*?background: var\(--sb-active-bg\);[\s\S]*?color: var\(--sb-active-ink\);/);
  });

  it("uses one sidebar style for the main and the project sidebar, with no class shared with page content", () => {
    for (const [component, panel] of [["src/components/Header.tsx", "site-header sb-panel"], ["src/components/ProjectSidebar.tsx", "psb sb-panel"]]) {
      const code = read(component);
      assert.match(code, /import "@\/styles\/sidebar\.css";/, component);
      assert.ok(code.includes(panel), component);
      assert.match(code, /"sb-link is-active" : "sb-link"/, component);
    }
    // No sidebar colours outside the shared file.
    for (const css of ["src/styles/header.css", "src/styles/dashboards/project-sidebar.css"]) {
      assert.doesNotMatch(read(css), /--brand-yellow|background: var\(--brand-dark\)/, css);
    }
    // "ps-" is the PERT-CPM progress sheet's prefix (it once made the sheet a fixed panel over the sidebar).
    const projectCss = read("src/styles/dashboards/project-sidebar.css");
    assert.doesNotMatch(projectCss, /(^|[\s,}])\.ps[\s{.,:-]/m);
    assert.doesNotMatch(read("src/styles/sidebar.css"), /(^|[\s,}])\.ps[\s{.,:-]/m);
  });

  it("shows the logo in the banner's colours: dark green artwork on cream in both sidebars, no tile on sign-in", () => {
    const globals = read("src/app/globals.css");
    assert.match(globals, /--logo-ink: var\(--brand-dark\);/); // the banner's dark green (its triangles)
    assert.match(globals, /--logo-tile: var\(--brand-cream\);/); // the banner's cream blocks
    const shared = read("src/styles/sidebar.css");
    assert.match(shared, /--sb-logo-tile: var\(--logo-tile\);/);
    assert.match(shared, /--sb-logo-ink: var\(--logo-ink\);/);
    for (const component of ["src/components/Header.tsx", "src/components/ProjectSidebar.tsx"]) {
      assert.match(read(component), /<div className="sb-brand">\s*<BrandLogo variant="tile" \/>/, component);
    }
    assert.match(read("src/components/LoginView.tsx"), /<BrandLogo \/>/); // plain: dark green, no tile
    const logo = read("src/components/BrandLogo.tsx");
    assert.doesNotMatch(logo, /LOGO\.png"|next\/image/); // coloured from CSS now
    assert.match(read("src/styles/components.css"), /background-color: currentColor;[\s\S]*?mask: url\("\/images\/logo-mark\.png"\)/);
  });

  it("uses the smaller sizes in both sidebars, with rows still easy to tap", () => {
    const shared = read("src/styles/sidebar.css");
    assert.match(shared, /--sb-item-font: 0\.875rem;/); // 14px
    assert.match(shared, /--sb-label-font: 0\.6875rem;/); // 11px
    assert.match(shared, /--sb-icon: 18px;/);
    assert.match(shared, /--sb-item-height: 40px;/);
    assert.match(shared, /@media \(max-width: 1023px\) \{\s*:root \{\s*--sb-item-height: 44px;/); // phones
    assert.match(shared, /\.sb-link \{[\s\S]*?font-weight: 500;[\s\S]*?min-height: var\(--sb-item-height\);[\s\S]*?width: 100%;/);
  });

  it("goes with a back-to-top button on every signed-in page", () => {
    assert.match(read("src/app/dashboard/layout.tsx"), /<BackToTop \/>/);
  });
});

describe("no breadcrumbs", () => {
  it("the project pages keep only their back buttons", () => {
    for (const page of ["page.tsx", "logbooks/page.tsx", "logbooks/[logbookId]/page.tsx", "schedule/page.tsx"]) {
      assert.doesNotMatch(read(`src/app/dashboard/projects/[projectId]/${page}`), /Breadcrumbs/, page);
    }
  });
});
