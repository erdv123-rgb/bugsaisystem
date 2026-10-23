"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { baselineUploadUrl, buildBaselineUpload, PERT_CPM_ACCEPT } from "@/lib/pert-cpm-upload";
import "@/styles/dashboards/project-revisions.css";

// Managers only, on a project created without a PERT-CPM: upload the baseline once. The file
// is stored unchanged; a second baseline is refused by the backend (later changes are revisions).
export default function PertCpmBaselineUpload({ projectId }: { projectId: string }) {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return setProblem("Choose the PERT-CPM file.");
    setBusy(true);
    setProblem("");
    const response = await requestJson<unknown>(baselineUploadUrl(projectId), { method: "POST", body: buildBaselineUpload(file, file.name) }, "The PERT-CPM could not be uploaded.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setProblem(response.message);
      return;
    }
    router.refresh(); // the viewer shows the stored baseline, the progress sheet its schedule
  }

  return (
    <form className="pr-upload" onSubmit={upload}>
      <p>Upload the contractor&apos;s PERT-CPM after verifying it. It is stored unchanged as the project&apos;s baseline, and its schedule is read from it when it is an Excel (.xlsx) or CSV file; later changes are uploaded as revisions.</p>
      <label>PERT-CPM file *<input type="file" accept={PERT_CPM_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} disabled={busy} required /></label>
      <div><button type="submit" className="pd-small-button" disabled={busy}>{busy ? "Uploading…" : "Upload PERT-CPM baseline"}</button></div>
      {problem && <p className="pd-location-error" role="alert">{problem}</p>}
    </form>
  );
}
