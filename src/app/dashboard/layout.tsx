import type { ReactNode } from "react";
import Header from "@/components/Header";

// Every signed-in page lives under /dashboard, so the shared header is added here once.
// (The sign-in page at / has no navigation: it is shown to signed-out visitors.)
export default function DashboardLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <Header />
      {children}
    </>
  );
}
