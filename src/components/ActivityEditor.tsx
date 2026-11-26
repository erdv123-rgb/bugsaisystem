"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import { blankRow, datesFromCpm, editActivitiesUrl, editPayload, rowsFromActivities, rowsTotal } from "@/lib/activity-editor";
import type { ActivityRow } from "@/lib/activity-editor";
import { formatAmount, WORK_SETTING_LABELS } from "@/lib/project-activities";
import type { SavedActivity, ScheduleSource, WorkSetting } from "@/lib/project-activities";

type Props = {
  projectId: string;
  activities: SavedActivity[];
  source: ScheduleSource | null;
};

type TextField = Exclude<keyof ActivityRow, "key" | "work_setting">;

// Edit the saved PERT-CPM schedule in the system (Schedule setup, managers only): every field of
// the item table, add or remove activities, then save the whole list. With dependencies the
// planned dates are calculated again with CPM from No. of Days and the predecessors; otherwise
// the planned start and finish are typed. The original PERT-CPM file is never changed.
export default function ActivityEditor({ projectId, activities, source }: Props) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [rows, setRows] = useState<ActivityRow[]>(() => rowsFromActivities(activities));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const cpm = datesFromCpm(source);

  function update(key: string, field: TextField | "work_setting", value: string) {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, [field]: value } : row)));
  }

  function insertAfter(index: number) {
    setRows((current) => [...current.slice(0, index + 1), blankRow(current, current[index]?.work_group), ...current.slice(index + 1)]);
  }

  function remove(key: string) {
    setRows((current) => current.filter((row) => row.key !== key));
  }

  function cancel() {
    setRows(rowsFromActivities(activities));
    setEditing(false);
    setError("");
  }

  async function save() {
    const checked = editPayload(rows, source);
    if (!checked.ok) return setError(checked.message);
    if (!(await confirmDialog("It replaces the current activities, and the planned progress, the SWA and the reports are calculated again from it. The original PERT-CPM file is not changed.", { title: "Save the edited schedule?", okLabel: "Save schedule" }))) return;
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(
      editActivitiesUrl(projectId),
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(checked.payload) },
      "The schedule could not be saved.",
    );
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    setEditing(false);
    setStatus(`Saved ${checked.payload.activities.length} activities.`);
    router.refresh();
  }

  const input = (row: ActivityRow, field: TextField, options: { label: string; width?: string; type?: string; inputMode?: "decimal" | "numeric" } ) => (
    <input
      aria-label={`${options.label}, ${row.code || "new activity"}`}
      type={options.type ?? "text"}
      inputMode={options.inputMode}
      value={row[field]}
      onChange={(event) => update(row.key, field, event.target.value)}
      disabled={busy}
      style={options.width ? { width: options.width } : undefined}
    />
  );

  return (
    <section className="pd-card ae" aria-label="Edit schedule">
      <div className="pd-card-head">
        <h2>Edit schedule</h2>
        {!editing && (
          <button type="button" className="pd-small-button" onClick={() => { setRows(rowsFromActivities(activities)); setEditing(true); setStatus(""); }}>
            Edit activities
          </button>
        )}
      </div>
      <p className="pd-card-sub">
        Change the saved PERT-CPM activities here: item no., description, unit, quantity, unit cost, amount, No. of Days and
        predecessors, or add and remove activities.{" "}
        {cpm
          ? "The planned dates are calculated again with CPM from No. of Days and the predecessors."
          : "This schedule's dates come from the file's dates or bar chart, so type the planned start and finish."}{" "}
        Only managers can edit; the original PERT-CPM file is not changed.
      </p>
      {status && <p className="pd-card-note" role="status">{status}</p>}

      {editing && (
        <>
          <div className="ae-table-wrap">
            <table className="ae-table">
              <thead>
                <tr>
                  <th>Code</th><th>Item No.</th><th>Work group</th><th>Description</th><th>Unit</th><th>Quantity</th><th>Unit cost</th>
                  <th>Amount</th><th>Days</th><th>Predecessors</th><th>Setting</th>
                  {!cpm && <><th>Planned start</th><th>Planned finish</th></>}
                  <th aria-label="Row actions" />
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.key}>
                    <td>{input(row, "code", { label: "Code", width: "5.5em" })}</td>
                    <td>{input(row, "item_no", { label: "Item No.", width: "6.5em" })}</td>
                    <td>{input(row, "work_group", { label: "Work group", width: "9em" })}</td>
                    <td>{input(row, "description", { label: "Description", width: "18em" })}</td>
                    <td>{input(row, "unit", { label: "Unit", width: "4.5em" })}</td>
                    <td>{input(row, "quantity", { label: "Quantity", width: "6.5em", inputMode: "decimal" })}</td>
                    <td>{input(row, "unit_cost", { label: "Unit cost", width: "7.5em", inputMode: "decimal" })}</td>
                    <td>{input(row, "amount", { label: "Amount", width: "8.5em", inputMode: "decimal" })}</td>
                    <td>{input(row, "duration_days", { label: "No. of Days", width: "4em", inputMode: "numeric" })}</td>
                    <td>{input(row, "predecessors", { label: "Predecessors", width: "7em" })}</td>
                    <td>
                      <select aria-label={`Work setting, ${row.code}`} value={row.work_setting} onChange={(event) => update(row.key, "work_setting", event.target.value as WorkSetting | "")} disabled={busy}>
                        <option value="">—</option>
                        {Object.entries(WORK_SETTING_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                    </td>
                    {!cpm && (
                      <>
                        <td>{input(row, "planned_start", { label: "Planned start", type: "date" })}</td>
                        <td>{input(row, "planned_finish", { label: "Planned finish", type: "date" })}</td>
                      </>
                    )}
                    <td className="ae-row-actions">
                      <button type="button" className="pd-small-button" onClick={() => insertAfter(index)} disabled={busy} title="Add an activity below">+ Row</button>
                      <button type="button" className="pd-small-button" onClick={() => remove(row.key)} disabled={busy || rows.length === 1} title="Remove this activity">Remove</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="pd-card-note">
            {rows.length} activities · Total amount {formatAmount(rowsTotal(rows))}. An empty amount is quantity × unit cost.
            Predecessors: other activities&apos; codes, separated by commas.
          </p>
          {error && <p className="pd-location-error" role="alert">{error}</p>}
          <div className="pd-memo-actions">
            <button type="button" className="pd-small-button" onClick={() => void save()} disabled={busy}>{busy ? "Saving…" : "Save schedule"}</button>
            <button type="button" className="pd-small-button" onClick={() => insertAfter(rows.length - 1)} disabled={busy}>Add activity</button>
            <button type="button" className="pd-small-button" onClick={cancel} disabled={busy}>Cancel</button>
          </div>
        </>
      )}
    </section>
  );
}
