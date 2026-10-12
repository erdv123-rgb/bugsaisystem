import type { Metadata } from "next";
import FormPreviewPage from "@/components/forms/FormPreviewPage";
import MonthlyDocument from "@/components/forms/MonthlyDocument";
import { requireFormViewer } from "@/lib/forms/access";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Monthly Progress Report (preview)" };

export default async function MonthlyPreview() {
  await requireFormViewer();
  return (
    <FormPreviewPage title="Monthly Progress Report" code={null}>
      <MonthlyDocument />
    </FormPreviewPage>
  );
}
