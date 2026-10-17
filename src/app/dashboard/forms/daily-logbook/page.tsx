import type { Metadata } from "next";
import FormPreviewPage from "@/components/forms/FormPreviewPage";
import LogbookDocument from "@/components/forms/LogbookDocument";
import LogbookUploadPanel from "@/components/forms/LogbookUploadPanel";
import { canEditLogbooks } from "@/lib/daily-logbooks";
import { requireFormViewer } from "@/lib/forms/access";
import { loadMyProjects } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Daily Construction Logbook Sheet (preview)" };

export default async function LogbookPreview() {
  const role = await requireFormViewer();
  // Site engineers get links to their projects' upload pages (the backend checks again).
  const upload = canEditLogbooks(role) ? { canUpload: true as const, projects: await loadMyProjects() } : { canUpload: false as const };
  return (
    <FormPreviewPage title="Daily Construction Logbook Sheet" code={"SD-ECO-ECO-008, Rev. 00"}>
      <LogbookUploadPanel {...upload} />
      <LogbookDocument />
    </FormPreviewPage>
  );
}
