import type { Metadata } from "next";
import ExcelSheetView from "@/components/forms/ExcelSheetView";
import FormPreviewPage from "@/components/forms/FormPreviewPage";
import PertDocument from "@/components/forms/PertDocument";
import { requireFormViewer } from "@/lib/forms/access";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "PERT-CPM (preview)" };

export default async function PertPreview() {
  await requireFormViewer();
  return (
    <FormPreviewPage title="PERT-CPM" code={null}>
      <PertDocument />
      <ExcelSheetView file="forms/templates/PERT-CPM.xlsx" title="PERT-CPM Excel file" />
    </FormPreviewPage>
  );
}
