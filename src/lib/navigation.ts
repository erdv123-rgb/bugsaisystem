// Main navigation shown in the shared Header on signed-in pages. No imports at runtime, so
// it is unit-tested directly.

export type NavItem = {
  label: string;
  /** Where the item goes. null = the page does not exist yet (shown as unavailable). */
  href: string | null;
  /** Paths that count as "this section" for the active state. */
  matches: string[];
  /** Shown only to these roles (every role when absent). */
  roles?: string[];
  /** Kept as a section (for the active state) but not shown in the sidebar. */
  hidden?: boolean;
};

export const NAV_ITEMS: NavItem[] = [
  // /dashboard redirects on the server to the dashboard of the user's own database role,
  // so Home never exposes another role's dashboard.
  { label: "Home", href: "/dashboard", matches: ["/dashboard"] },
  // The Forms pages stay (linked from the project page) but are not listed in the sidebar.
  // Kept here so Home is not marked active on /dashboard/forms.
  { label: "Forms", href: "/dashboard/forms", matches: ["/dashboard/forms"], hidden: true },
  // The roles that work with projects (canOpenProjects): the admin manages accounts and
  // security only and has no project pages.
  { label: "Projects", href: "/dashboard/projects/assign", matches: ["/dashboard/projects"], roles: ["manager", "site_engineer", "contractor"] },
  // Every role: shown in the account area at the bottom of the sidebar (with Sign out), not in
  // this list. Kept here so Home is not marked active on /dashboard/profile.
  { label: "Profile", href: "/dashboard/profile", matches: ["/dashboard/profile"], hidden: true },
];

/** The account area's Profile item (src/components/Header.tsx). */
export const PROFILE_ITEM = NAV_ITEMS.find((item) => item.label === "Profile") as NavItem;

/** The sidebar items a signed-in user with this role sees (null: role unknown, only items for everyone). */
export function navItemsFor(role: string | null): NavItem[] {
  return NAV_ITEMS.filter((item) => !item.hidden && (!item.roles || (role !== null && item.roles.includes(role))));
}

/** Length of the item's longest path that is the current path or above it (0 = no match). */
function matchLength(pathname: string, item: NavItem): number {
  const lengths = item.matches
    .filter((path) => pathname === path || pathname.startsWith(`${path}/`))
    .map((path) => path.length);
  return Math.max(0, ...lengths);
}

/**
 * True when the current path is the item's path or a page below it, and no other item
 * matches it more specifically (so Home is not active on /dashboard/forms).
 */
export function isNavItemActive(pathname: string | null, item: NavItem): boolean {
  if (!pathname) return false;
  const length = matchLength(pathname, item);
  return length > 0 && NAV_ITEMS.every((other) => matchLength(pathname, other) <= length);
}
