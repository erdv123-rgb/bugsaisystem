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
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
