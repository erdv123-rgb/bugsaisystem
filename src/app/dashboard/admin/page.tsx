import type { Metadata } from "next";
import AdminConsole from "@/components/AdminConsole";
import DashboardShell from "@/components/DashboardShell";
import GeneralWeather from "@/components/GeneralWeather";
import DocumentWorkspace from "@/components/DocumentWorkspace";
import StatGrid from "@/components/StatGrid";
import { loadDashboard } from "@/lib/dashboard";
import "@/styles/dashboards/admin.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Admin dashboard" };

export default async function AdminDashboard() {
  // Only an admin gets data here; anyone else is redirected to their own dashboard.
  const data = await loadDashboard("admin");
  const overview = data.admin;

  return (
    <DashboardShell
      className="dash-admin"
      kicker="Admin dashboard"
      title="Manage users, roles and documents."
      intro="See the system at a glance, approve new accounts, assign roles and manage the documents in the system."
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
            { label: "Documents (all users)", value: overview.documents_total },
            { label: "Vector store", value: overview.vector_store === "ok" ? "Online" : "Offline", alert: overview.vector_store !== "ok" },
          ]}
        />
      )}

      <div className="md-stack">
        <GeneralWeather />
      </div>

      <AdminConsole currentUsername={data.username} />

      <section className="section" aria-label="My workspace">
        <p className="kicker">My documents and AI Q&amp;A</p>
        <DocumentWorkspace initialDocuments={data.documents ?? []} showStats={false} documentsHeading="My documents" />
      </section>
    </DashboardShell>
  );
}
