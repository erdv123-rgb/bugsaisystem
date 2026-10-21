import { notFound, redirect } from "next/navigation";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// The activity editor moved to Schedule setup; old links and bookmarks lead there.
export default async function ProjectActivitiesPage({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  if (!isUuid(projectId)) notFound();
  redirect(`/dashboard/projects/${projectId}/schedule`);
}
