import type { Metadata } from "next";
import FormPreviewPage from "@/components/forms/FormPreviewPage";
import SwaDocument from "@/components/forms/SwaDocument";
import { requireFormViewer } from "@/lib/forms/access";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Statement of Work Accomplished (preview)" };

export default async function SwaPreview() {
  await requireFormViewer();
  return (
    <FormPreviewPage title="Statement of Work Accomplished" code={null}>
      <SwaDocument />
    </FormPreviewPage>
  );
}
