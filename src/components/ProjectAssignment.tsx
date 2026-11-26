"use client";

import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import DeleteProjectButton from "@/components/DeleteProjectButton";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import type { ApiResult } from "@/lib/api-client";
import { createProjectRequest, PERT_CPM_ACCEPT } from "@/lib/pert-cpm-upload";
import { formatProjectDate, projectStatusLabel } from "@/lib/project-home";
import { EMPTY_PROJECT_FORM, PROJECT_STATUSES, userLabel, validateNewProject } from "@/lib/project-assignment";
import type { AssignableUser, NewProjectForm, ProjectMember } from "@/lib/project-assignment";
import { roleLabel } from "@/lib/roles";
import type { ProjectSummary } from "@/lib/types";
import "@/styles/dashboards/project-assignment.css";

type Props = {
  /** "all": manager (every project, creates projects, manages members). "view": site engineer
   *  (own projects, members shown read-only). */
  access: "all" | "view";
  username: string;
  initialProjects: ProjectSummary[];
  loadError?: string;
  /** Managers: "Delete project" in the selected project's panel (the backend checks again). */
  canDelete?: boolean;
  /** Managers: the optional PERT-CPM file and the coordinates in "Create project". */
  canUploadPertCpm?: boolean;
  canSetLocation?: boolean;
};

type Notice = { kind: "success" | "error"; text: string } | null;
type ProjectData = [ApiResult<ProjectMember[]>, ApiResult<AssignableUser[]>];

const NO_ASSIGNABLE: ApiResult<AssignableUser[]> = { ok: true, data: [] };

/** The members of a project, and (managers only) the users who may be added. */
function fetchProject(projectId: string, manage: boolean): Promise<ProjectData> {
  return Promise.all([
    requestJson<ProjectMember[]>(`/api/projects/${projectId}/members`, undefined, "Members could not be loaded."),
    manage ? requestJson<AssignableUser[]>(`/api/projects/${projectId}/assignable-users`, undefined, "Users could not be loaded.") : Promise.resolve(NO_ASSIGNABLE),
  ]);
}

// Project assignment: choose a project and see its members. Managers also add or remove
// members and create projects (with the PERT-CPM file and the coordinates); site engineers
// only see the members of their own projects. Every action is checked by the backend; the
// page only offers what the signed-in role is expected to be allowed to do.
export default function ProjectAssignment({ access, username, initialProjects, loadError, canDelete = false, canUploadPertCpm = false, canSetLocation = false }: Props) {
  const router = useRouter();
  const [projects, setProjects] = useState(initialProjects);
  const [listError, setListError] = useState(loadError ?? "");
  const [selectedId, setSelectedId] = useState(initialProjects[0]?.id ?? "");
  const [members, setMembers] = useState<ProjectMember[]>([]);
  const [assignable, setAssignable] = useState<AssignableUser[]>([]);
  const [assignableError, setAssignableError] = useState("");
  const [addUserId, setAddUserId] = useState("");
  const [loadedFor, setLoadedFor] = useState("");
  const loadingProject = selectedId !== "" && loadedFor !== selectedId;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<NewProjectForm>(EMPTY_PROJECT_FORM);
  const [file, setFile] = useState<File | null>(null);
  const [createNotice, setCreateNotice] = useState<Notice>(null);
  const selected = projects.find((project) => project.id === selectedId) ?? null;
  const manage = access === "all";

  const signedOut = useCallback((status: number) => {
    if (status !== 401) return false;
    router.replace("/");
    return true;
  }, [router]);

  const refreshProjects = useCallback(async (selectId?: string) => {
    const response = await requestJson<ProjectSummary[]>(access === "all" ? "/api/projects" : "/api/projects/me", undefined, "Projects could not be loaded.");
    if (!response.ok) {
      if (!signedOut(response.status)) setListError(response.message);
      return;
    }
    setListError("");
    setProjects(response.data);
    setSelectedId((current) => {
      const wanted = selectId ?? current;
      return response.data.some((project) => project.id === wanted) ? wanted : response.data[0]?.id ?? "";
    });
  }, [access, signedOut]);

  // Members and assignable users of one project, applied to the page in a second step so a
  // response for a project that is no longer selected can be ignored.
  const applyProject = useCallback((projectId: string, [memberResponse, assignableResponse]: ProjectData) => {
    setLoadedFor(projectId);
    if (!memberResponse.ok) {
      if (!signedOut(memberResponse.status)) setNotice({ kind: "error", text: memberResponse.message });
      setMembers([]);
    } else {
      setMembers(memberResponse.data);
    }
    if (!assignableResponse.ok) {
      if (!signedOut(assignableResponse.status)) setAssignableError(assignableResponse.message);
      setAssignable([]);
    } else {
      setAssignableError("");
      setAssignable(assignableResponse.data);
    }
    setAddUserId("");
  }, [signedOut]);

  const loadProject = useCallback(async (projectId: string) => {
    applyProject(projectId, await fetchProject(projectId, manage));
  }, [applyProject, manage]);

  // Load the selected project's data whenever the selection changes. With no project
  // selected, the members panel is not shown.
  useEffect(() => {
    if (!selectedId) return;
    let current = true;
    void fetchProject(selectedId, manage).then((data) => {
      if (current) applyProject(selectedId, data);
    });
    return () => {
      current = false;
    };
  }, [selectedId, applyProject, manage]);

  function selectProject(projectId: string) {
    setNotice(null);
    setSelectedId(projectId);
  }

  async function addMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const user = assignable.find((candidate) => candidate.user_id === addUserId);
    if (!selected || !user) {
      setNotice({ kind: "error", text: "Choose a user to add." });
      return;
    }
    setBusy(true);
    const response = await requestJson<ProjectMember>(
      `/api/projects/${selected.id}/members`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ user_id: user.user_id }) },
      "The user could not be added.",
    );
    setBusy(false);
    if (!response.ok) {
      if (!signedOut(response.status)) setNotice({ kind: "error", text: response.message });
      return;
    }
    setNotice({ kind: "success", text: `${userLabel(user)} was added to ${selected.name}.` });
    await loadProject(selected.id);
  }

  async function removeMember(member: ProjectMember) {
    if (!selected) return;
    const self = member.username === username;
    const question = self ? `Remove yourself from ${selected.name}? You will no longer see this project.` : `Remove ${userLabel(member)} from ${selected.name}?`;
    if (!(await confirmDialog(question, { title: self ? "Remove yourself?" : "Remove member?", okLabel: "Remove", danger: true }))) return;
    setBusy(true);
    const response = await requestJson<unknown>(`/api/projects/${selected.id}/members/${member.user_id}`, { method: "DELETE" }, "The member could not be removed.");
    setBusy(false);
    if (!response.ok) {
      if (!signedOut(response.status)) setNotice({ kind: "error", text: response.message });
      return;
    }
    setNotice({ kind: "success", text: `${userLabel(member)} was removed from ${selected.name}.` });
    await loadProject(selected.id);
  }

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const checked = validateNewProject(form);
    if (!checked.ok) {
      setCreateNotice({ kind: "error", text: checked.message });
      return;
    }
    const element = event.currentTarget;
    const withFile = canUploadPertCpm ? file : null;
    const request = createProjectRequest(checked.payload, withFile);
    setBusy(true);
    const response = await requestJson<ProjectSummary>(request.url, request.init, "The project could not be created.");
    setBusy(false);
    if (!response.ok) {
      if (!signedOut(response.status)) setCreateNotice({ kind: "error", text: response.message });
      return;
    }
    const baseline = withFile ? " with its PERT-CPM baseline" : canUploadPertCpm ? ". Upload its PERT-CPM on the project page" : "";
    setCreateNotice({ kind: "success", text: `Project ${response.data.project_code} was created${baseline}.` });
    setForm(EMPTY_PROJECT_FORM);
    setFile(null);
    element.reset();
    setNotice(null);
    await refreshProjects(response.data.id);
  }

  const field = (key: keyof NewProjectForm) => ({
    value: form[key],
    onChange: (event: { target: { value: string } }) => setForm((current) => ({ ...current, [key]: event.target.value })),
    disabled: busy,
  });

  return (
    <div className="assign">
      {access === "all" && (
        <section className="assign-panel" aria-label="Create project">
          <div className="assign-heading">
            <h2>Create project</h2>
            <button type="button" onClick={() => setCreating((open) => !open)} aria-expanded={creating}>{creating ? "Close" : "New project"}</button>
          </div>
          {creating && (
            <form className="assign-create" onSubmit={createProject}>
              <label>Project code *<input {...field("project_code")} maxLength={50} required /></label>
              <label>Project name *<input {...field("name")} maxLength={255} required /></label>
              <label className="assign-wide">Location *<input {...field("location")} maxLength={500} required /></label>
              {canSetLocation && (
                <>
                  <label>Latitude<input {...field("latitude")} inputMode="decimal" placeholder="Optional" /></label>
                  <label>Longitude<input {...field("longitude")} inputMode="decimal" placeholder="Optional" /></label>
                </>
              )}
              <label>Start date *<input type="date" {...field("start_date")} required /></label>
              <label>End date *<input type="date" {...field("end_date")} required /></label>
              <label>Status
                <select {...field("status")}>
                  {PROJECT_STATUSES.map((status) => <option key={status} value={status}>{projectStatusLabel(status)}</option>)}
                </select>
              </label>
              {canUploadPertCpm && (
                <label className="assign-wide">PERT-CPM file (optional)
                  <input type="file" accept={PERT_CPM_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} disabled={busy} />
                  <small>The contractor&apos;s PERT-CPM, verified by you. It is stored unchanged as the project&apos;s baseline; without it, upload it later on the project page.</small>
                </label>
              )}
              <div className="assign-actions"><button type="submit" disabled={busy}>{busy ? "Creating…" : "Create project"}</button></div>
            </form>
          )}
          {createNotice && <p className={`assign-notice assign-notice--${createNotice.kind}`} role={createNotice.kind === "error" ? "alert" : "status"}>{createNotice.text}</p>}
        </section>
      )}

      <div className="assign-body">
        <section className="assign-panel assign-projects" aria-label="Projects">
          <h2>{access === "all" ? "All projects" : "Your projects"}</h2>
          {listError ? (
            <p className="assign-notice assign-notice--error" role="alert">{listError}</p>
          ) : projects.length === 0 ? (
            <p className="assign-empty">{access === "all" ? "No projects yet. Create one to start assigning members." : "You are not assigned to a project yet."}</p>
          ) : (
            <ul>
              {projects.map((project) => (
                <li key={project.id}>
                  <button type="button" aria-pressed={project.id === selectedId} onClick={() => selectProject(project.id)}>
                    <strong>{project.name}</strong>
                    <span>{project.project_code} · {projectStatusLabel(project.status)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="assign-panel assign-detail" aria-label="Project members">
          {!selected ? (
            <p className="assign-empty">Select a project to see its members.</p>
          ) : (
            <>
              <div className="assign-project">
                <h2>{selected.name}</h2>
                <p>{selected.project_code} · {projectStatusLabel(selected.status)} · {formatProjectDate(selected.start_date)} – {formatProjectDate(selected.end_date)}</p>
                <p><Link href={`/dashboard/projects/${selected.id}`}>Open project page</Link></p>
                {/* A div, not a p: the button brings its <dialog>, whose block content may not sit in a <p>. */}
                {canDelete && <div className="assign-delete"><DeleteProjectButton key={selected.id} projectId={selected.id} projectCode={selected.project_code} projectName={selected.name} /></div>}
              </div>
              {notice && <p className={`assign-notice assign-notice--${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</p>}

              <h3>Current members</h3>
              {loadingProject ? (
                <p className="assign-empty">Loading…</p>
              ) : members.length === 0 ? (
                <p className="assign-empty">No members yet.</p>
              ) : (
                <ul className="assign-members">
                  {members.map((member) => (
                    <li key={member.user_id}>
                      <span><strong>{userLabel(member)}</strong><small>{roleLabel(member.role)}</small></span>
                      {manage && <button type="button" className="button-quiet" onClick={() => removeMember(member)} disabled={busy}>Remove</button>}
                    </li>
                  ))}
                </ul>
              )}

              {manage ? (
                <>
                  <h3>Add member</h3>
                  {assignableError ? (
                    <p className="assign-empty">{assignableError}</p>
                  ) : (
                    <form className="assign-add" onSubmit={addMember}>
                      <select value={addUserId} onChange={(event) => setAddUserId(event.target.value)} disabled={busy || loadingProject || assignable.length === 0} aria-label="User to add">
                        <option value="">{assignable.length === 0 ? "No users available to add" : "Choose a user"}</option>
                        {assignable.map((user) => <option key={user.user_id} value={user.user_id}>{userLabel(user)} — {roleLabel(user.role)}</option>)}
                      </select>
                      <button type="submit" disabled={busy || !addUserId}>Add</button>
                    </form>
                  )}
                  <p className="assign-hint">Only active users with a project role can be added. Users waiting for approval and administrators are not listed.</p>
                </>
              ) : (
                <p className="assign-hint">Project members are managed by the managers.</p>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
