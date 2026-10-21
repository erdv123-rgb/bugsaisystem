"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { isNavItemActive, navItemsFor } from "@/lib/navigation";
import BrandLogo from "./BrandLogo";
import "@/styles/header.css";

// Shared site header for signed-in pages: logo on the left, main navigation on the right.
// Rendered once by src/app/dashboard/layout.tsx, with the signed-in user's role (items such as
// Projects are hidden from roles that may not open them; the backend checks again).
export default function Header({ role }: { role: string | null }) {
  const pathname = usePathname();

  return (
    <header className="site-header">
      <div className="site-header-brand">
        <BrandLogo />
      </div>
      <nav className="site-nav" aria-label="Main">
        <ul className="site-nav-list">
          {navItemsFor(role).map((item) => {
            const active = isNavItemActive(pathname, item);
            return (
              <li key={item.label}>
                {item.href ? (
                  <Link
                    href={item.href}
                    className={active ? "site-nav-link is-active" : "site-nav-link"}
                    aria-current={active ? "page" : undefined}
                  >
                    {item.label}
                  </Link>
                ) : (
                  <span className="site-nav-link is-unavailable" aria-disabled="true" title={`${item.label} is not available yet`}>
                    {item.label}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      </nav>
    </header>
  );
}
