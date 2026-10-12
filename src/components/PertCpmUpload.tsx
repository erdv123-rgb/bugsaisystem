"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { buildPertCpmSubmission, checkPertCpmSubmission, formatFileSize, PERT_CPM_ACCEPT, PERT_CPM_SUBMIT_URL } from "@/lib/pert-cpm-upload";
import { EMPTY_PROJECT_FORM, PROJECT_STATUSES, validateNewProject } from "@/lib/project-assignment";
import type { NewProjectForm } from "@/lib/project-assignment";
import type { ProjectDetail } from "@/lib/project-detail";
import { projectStatusLabel } from "@/lib/project-home";
import "@/styles/dashboards/pert-cpm-upload.css";

// Contractor homepage only: "Upload PERT-CPM" starts a new project. The contractor types the
// basic project details (the file itself is never read), and the backend creates the project
// with the contractor as its first member and stores the original file as its baseline.
export default function PertCpmUpload() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<NewProjectForm>(EMPTY_PROJECT_FORM);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<ProjectDetail | null>(null);
  const checked = checkPertCpmSubmission(validateNewProject(form), file);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!checked.ok) {
      setError(checked.message);
      return;
    }
    const element = event.currentTarget;
    setBusy(true);
    setError("");
    setCreated(null);
    const body = buildPertCpmSubmission(checked.payload, file as File, (file as File).name);
    const response = await requestJson<ProjectDetail>(PERT_CPM_SUBMIT_URL, { method: "POST", body }, "Upload failed.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) {
        router.replace("/");
        return;
      }
      setError(response.message);
      return;
    }
    setCreated(response.data);
    setForm(EMPTY_PROJECT_FORM);
    setFile(null);
    element.reset();
    setOpen(false);
    router.refresh(); // the new project appears in the project list below
  }

  const field = (key: keyof NewProjectForm) => ({
    value: form[key],
    onChange: (event: { target: { value: string } }) => setForm((current) => ({ ...current, [key]: event.target.value })),
    disabled: busy,
  });

  return (
    <section className="pert-upload" aria-label="Upload PERT-CPM">
      <div className="pert-upload-heading">
        <div>
          <h2>PERT-CPM</h2>
          <p>Start a project by uploading its PERT-CPM. Enter the basic project details; the PERT-CPM file is stored unchanged as the project&apos;s baseline plan.</p>
        </div>
        <button type="button" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
          {open ? "Close" : "Upload PERT-CPM"}
        </button>
      </div>

      {open && (
        <form className="pert-upload-form" onSubmit={submit}>
          <h3 className="pert-upload-wide">Create project from PERT-CPM</h3>
          <label>Project name *<input {...field("name")} maxLength={255} required /></label>
          <label>Project code *<input {...field("project_code")} maxLength={50} required /></label>
          <label className="pert-upload-wide">Location *<input {...field("location")} maxLength={500} required /></label>
          <label>Start date *<input type="date" {...field("start_date")} required /></label>
          <label>End date *<input type="date" {...field("end_date")} required /></label>
          <label>Latitude<input {...field("latitude")} inputMode="decimal" placeholder="Optional" /></label>
          <label>Longitude<input {...field("longitude")} inputMode="decimal" placeholder="Optional" /></label>
          <label>Status
            <select {...field("status")}>
              {PROJECT_STATUSES.map((status) => <option key={status} value={status}>{projectStatusLabel(status)}</option>)}
            </select>
          </label>
          <label>PERT-CPM file *<input type="file" accept={PERT_CPM_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} disabled={busy} required /></label>
          <p className="pert-upload-note pert-upload-wide">Latitude and longitude place the project on the map and give its weather. The activities, schedule and costing stay in the PERT-CPM file.</p>
          <div className="pert-upload-wide">
            {/* Disabled only while uploading: a click on an incomplete form shows what is missing. */}
            <button type="submit" disabled={busy}>{busy ? "Uploading…" : "Upload PERT-CPM"}</button>
          </div>
        </form>
      )}

      {error && <p className="pert-upload-error" role="alert">{error}</p>}
      {created && (
        <div className="pert-upload-success" role="status">
          <p><strong>PERT-CPM uploaded successfully. The project was created.</strong></p>
          <dl>
            <div><dt>Project</dt><dd>{created.name} ({created.project_code})</dd></div>
            {created.pert_cpm && <div><dt>File</dt><dd>{created.pert_cpm.filename} ({formatFileSize(created.pert_cpm.size_bytes)})</dd></div>}
            <div><dt>Status</dt><dd>Stored as the project&apos;s PERT-CPM baseline</dd></div>
          </dl>
          <p><Link href={`/dashboard/projects/${created.id}`}>Open project</Link></p>
        </div>
      )}
    </section>
  );
}
