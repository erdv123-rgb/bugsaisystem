import { ExcelFileView } from "@/components/forms/ExcelSheetView";
import { fetchFileFromBackend } from "@/lib/backend";

// A project's uploaded PERT-CPM Excel file, drawn on the server as Excel shows it (the
// backend checks that the user may see the project).
export default async function PertCpmExcel({ projectId }: { projectId: string }) {
  const data = await fetchFileFromBackend(`/api/v1/projects/${projectId}/pert-cpm/file`);
  if (!data) return <p className="xlsx-error">The Excel file could not be loaded. Download it to view it in Excel.</p>;
  return <ExcelFileView data={data} />;
}
