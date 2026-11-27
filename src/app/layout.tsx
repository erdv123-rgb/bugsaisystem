import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "@/styles/components.css";

export const metadata: Metadata = {
  title: "Construction System",
  description: "Construction project monitoring: PERT-CPM schedules, daily logbooks, progress and reports.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // suppressHydrationWarning: browser extensions (e.g. QuillBot's data-qb-installed) add attributes
    // to <html> before React loads. It covers only this element's own attributes, not the page.
    <html lang="en" suppressHydrationWarning>
      <body>{children}</body>
    </html>
  );
}
