import Link from "next/link";
import { logbooksPagePath } from "@/lib/daily-logbooks";
import type { MyProjects } from "@/lib/projects";

type Props =
  /** A site engineer: their projects (GET /projects/me), each linking to its upload page. */
  | { canUpload: true; projects: MyProjects }
  | { canUpload: false };

// Shown above the blank logbook form: filled logbooks are uploaded, read and reviewed on a
// project's Daily logbooks page, never here. This only links there.
export default function LogbookUploadPanel(props: Props) {
  if (!props.canUpload) {
    return (
      <section className="panel doc-upload no-print" aria-label="Filled logbooks">
        <p>Filled logbooks are uploaded by each project&apos;s site engineer and are listed on the project&apos;s Daily logbooks page.</p>
      </section>
    );
  }
  const { projects } = props;
  return (
    <section className="panel doc-upload no-print" aria-label="Upload a filled logbook">
      <h2>Upload a filled logbook</h2>
      {!projects.ok ? (
        <p>{projects.message}</p>
      ) : projects.projects.length === 0 ? (
        <p>You have not been assigned to a project yet. Logbooks can be uploaded once you are a member of a project.</p>
      ) : (
        <>
          <p>Choose the project. The scan is uploaded, read and reviewed on that project&apos;s Daily logbooks page.</p>
          <ul className="doc-upload-projects">
            {projects.projects.map((project) => (
              <li key={project.id}>
                <Link href={logbooksPagePath(project.id)}>{project.name}</Link> <span>{project.project_code}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
