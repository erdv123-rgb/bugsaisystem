import type { Metadata } from "next";
import FormPreviewPage from "@/components/forms/FormPreviewPage";
import LogbookDocument from "@/components/forms/LogbookDocument";
import { requireFormViewer } from "@/lib/forms/access";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Daily Construction Logbook Sheet (preview)" };

export default async function LogbookPreview() {
  await requireFormViewer();
  return (
    <FormPreviewPage title="Daily Construction Logbook Sheet" code={"SD-ECO-ECO-008, Rev. 00"}>
      <LogbookDocument />
    </FormPreviewPage>
  );
}
