"use client";

import { useEffect, useState } from "react";
import type { PageSection } from "@/lib/section-nav";

// The project page's section bar: stays at the top while scrolling, jumps to a section, and marks
// the section being read (styles: .pd-sections in src/styles/dashboards/project-detail.css).
export default function ProjectSectionNav({ sections }: { sections: PageSection[] }) {
  const [current, setCurrent] = useState(sections[0]?.id ?? "");

  useEffect(() => {
    const elements = sections.map((section) => document.getElementById(section.id)).filter((element): element is HTMLElement => element !== null);
    if (elements.length === 0 || typeof IntersectionObserver === "undefined") return;
    const visible = new Map<string, boolean>();
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) visible.set(entry.target.id, entry.isIntersecting);
      // The first section (in page order) in the band below the bar.
      const first = elements.find((element) => visible.get(element.id));
      if (first) setCurrent(first.id);
    }, { rootMargin: "-90px 0px -55% 0px" });
    for (const element of elements) observer.observe(element);
    return () => observer.disconnect();
  }, [sections]);

  function jump(event: React.MouseEvent<HTMLAnchorElement>, id: string) {
    const target = document.getElementById(id);
    if (!target) return;
    event.preventDefault();
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    target.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
    history.replaceState(null, "", `#${id}`);
    setCurrent(id);
  }

  return (
    <nav className="pd-sections no-print" aria-label="Sections of this project">
      <ul>
        {sections.map((section) => (
          <li key={section.id}>
            <a href={`#${section.id}`} className={current === section.id ? "is-current" : undefined}
              aria-current={current === section.id ? "location" : undefined} onClick={(event) => jump(event, section.id)}>
              {section.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
