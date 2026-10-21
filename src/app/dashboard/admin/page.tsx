import type { Metadata } from "next";
import AdminConsole from "@/components/AdminConsole";
import DashboardShell from "@/components/DashboardShell";
import DocumentWorkspace from "@/components/DocumentWorkspace";
import StatGrid from "@/components/StatGrid";
import { loadDashboard } from "@/lib/dashboard";
import "@/styles/dashboards/admin.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Admin dashboard" };

// The admin manages accounts and security only: approving accounts, roles, deactivation and
// the users' personal documents. Projects and their data (files, schedules, logbooks,
// progress, weather) are not shown to the admin; the backend refuses them too.
export default async function AdminDashboard() {
  // Only an admin gets data here; anyone else is redirected to their own dashboard.
  const data = await loadDashboard("admin");
  const overview = data.admin;

  return (
    <DashboardShell
      className="dash-admin"
      kicker="Admin dashboard"
      title="Manage accounts and security."
      intro="Approve new accounts, assign roles, deactivate accounts and manage the users' personal documents. Projects are managed by the managers."
      username={data.username}
      role={data.role}
    >
      {overview && (
        <StatGrid
          label="System overview"
          stats={[
            { label: "Users", value: overview.users_total },
            { label: "Pending approval", value: overview.pending_users, alert: overview.pending_users > 0 },
            { label: "Deactivated", value: overview.inactive_users },
            { label: "Personal documents (all users)", value: overview.documents_total },
            { label: "Vector store", value: overview.vector_store === "ok" ? "Online" : "Offline", alert: overview.vector_store !== "ok" },
          ]}
        />
      )}

      <AdminConsole currentUsername={data.username} />

      <section className="section" aria-label="My workspace">
        <p className="kicker">My documents and AI Q&amp;A</p>
        <DocumentWorkspace initialDocuments={data.documents ?? []} showStats={false} documentsHeading="My documents" />
      </section>
    </DashboardShell>
  );
}
