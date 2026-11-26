"use client";

import { useEffect, useState } from "react";

// A round "back to top" button at the bottom right, shown once the page is scrolled down (every
// signed-in page; styles: .back-to-top in src/styles/components.css).
export default function BackToTop() {
  const [shown, setShown] = useState(false);

  useEffect(() => {
    const update = () => setShown(window.scrollY > 600);
    update();
    window.addEventListener("scroll", update, { passive: true });
    return () => window.removeEventListener("scroll", update);
  }, []);

  if (!shown) return null;
  return (
    <button type="button" className="back-to-top no-print" aria-label="Back to top" title="Back to top"
      onClick={() => window.scrollTo({ top: 0, behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" })}>
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5" /></svg>
    </button>
  );
}
