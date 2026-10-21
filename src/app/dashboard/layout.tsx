import type { ReactNode } from "react";
import Header from "@/components/Header";
import { getSignedInUser } from "@/lib/dashboard";

// Every signed-in page lives under /dashboard, so the shared header is added here once, with
// the user's role for the navigation. (The sign-in page at / has no navigation.)
export default async function DashboardLayout({ children }: { children: ReactNode }) {
  const user = await getSignedInUser();
  return (
    <>
      <Header role={user?.role ?? null} />
      {children}
    </>
  );
}
