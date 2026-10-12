import type { Metadata } from "next";
import FormPreviewPage from "@/components/forms/FormPreviewPage";
import WeeklyDocument from "@/components/forms/WeeklyDocument";
import { requireFormViewer } from "@/lib/forms/access";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Weekly Accomplishment Report (preview)" };

export default async function WeeklyPreview() {
  await requireFormViewer();
  return (
    <FormPreviewPage title="Weekly Accomplishment Report" code={"SD-ECO-ECO-009, Rev. 00"}>
      <WeeklyDocument />
    </FormPreviewPage>
  );
}
