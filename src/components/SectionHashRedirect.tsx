"use client";

import { useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { projectSectionPath } from "@/lib/section-nav";

// Old links to a section of the project page used #<section> (the page was one long scroll).
// The page now shows one section per ?section=<id>: an old link opens that section instead. The
// server decides whether this user may see it (else Overview).
export default function SectionHashRedirect({ projectId }: { projectId: string }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  useEffect(() => {
    let hash = "";
    try {
      hash = decodeURIComponent(window.location.hash.slice(1));
    } catch {
      return; // not a section name
    }
    if (!hash || searchParams.has("section") || !/^[a-z-]{1,40}$/.test(hash)) return;
    router.replace(projectSectionPath(projectId, hash));
  }, [projectId, router, searchParams]);
  return null;
}
