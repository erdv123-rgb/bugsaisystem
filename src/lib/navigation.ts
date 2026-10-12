// Main navigation shown in the shared Header on signed-in pages.
// To connect Profile later, create the page and set its `href`.

export type NavItem = {
  label: string;
  /** Where the item goes. null = the page does not exist yet (shown as unavailable). */
  href: string | null;
  /** Paths that count as "this section" for the active state. */
  matches: string[];
};

export const NAV_ITEMS: NavItem[] = [
  // /dashboard redirects on the server to the dashboard of the user's own database role,
  // so Home never exposes another role's dashboard.
  { label: "Home", href: "/dashboard", matches: ["/dashboard"] },
  { label: "Forms", href: "/dashboard/forms", matches: ["/dashboard/forms"] },
  { label: "Projects", href: "/dashboard/projects/assign", matches: ["/dashboard/projects"] },
  { label: "Profile", href: null, matches: ["/profile"] }, // no Profile page yet
];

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
