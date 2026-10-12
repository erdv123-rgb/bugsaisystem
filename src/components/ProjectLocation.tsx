"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { mapLinkUrl } from "@/lib/project-detail";
import type { Coordinates } from "@/lib/project-detail";
import { geocodeMessage, geocodeUrl, locationUrl } from "@/lib/project-location";
import type { GeocodePlace } from "@/lib/project-location";

// Leaflet needs the browser, so the map is never rendered on the server.
const ProjectMapCanvas = dynamic(() => import("./ProjectMapCanvas"), {
  ssr: false,
  loading: () => <div className="pd-leaflet pd-leaflet-loading">Loading map…</div>,
});

type Props = {
  projectId: string;
  name: string;
  location: string;
  coordinates: Coordinates | null;
  /** Offer "Set location" (the backend checks the permission again). */
  canEdit: boolean;
};

// The project's location on an OpenStreetMap map. Only the project's stored coordinates are
// shown. An authorized user can search the address or click the map to place the marker;
// nothing is saved until they press Save, and the device location is never used.
export default function ProjectLocation({ projectId, name, location, coordinates, canEdit }: Props) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Coordinates | null>(null);
  const [query, setQuery] = useState(location);
  const [results, setResults] = useState<GeocodePlace[] | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "search" | "save">("");

  async function search(text: string) {
    setBusy("search");
    setError("");
    setMessage("");
    const response = await requestJson<{ results: GeocodePlace[] }>(geocodeUrl(projectId, text), undefined, "The address search failed. Place the marker on the map instead.");
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setResults(null);
      setError(response.message);
      return;
    }
    setResults(response.data.results);
    setMessage(geocodeMessage(response.data.results));
    // A single match is placed as a suggestion; several matches are left for the user to choose.
    const [only] = response.data.results;
    setDraft(response.data.results.length === 1 ? { latitude: only.latitude, longitude: only.longitude } : null);
  }

  function startEditing() {
    setEditing(true);
    setDraft(null);
    setResults(null);
    setError("");
    setQuery(location);
    setMessage("Click the map to place the marker at the construction site, or search the address.");
    // Without saved coordinates, try the project's own address first.
    if (!coordinates) void search(location);
  }

  function cancel() {
    setEditing(false);
    setDraft(null);
    setResults(null);
    setMessage("");
    setError("");
  }

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = query.trim();
    if (text.length < 3) return setError("Enter an address of at least 3 characters.");
    void search(text);
  }

  async function save() {
    if (!draft) return;
    setBusy("save");
    setError("");
    const response = await requestJson(
      locationUrl(projectId),
      { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ latitude: draft.latitude, longitude: draft.longitude }) },
      "The location could not be saved.",
    );
    setBusy("");
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      setError(response.message);
      return;
    }
    cancel();
    router.refresh(); // reloads the page with the saved marker and the forecast for it
  }

  const showMap = Boolean(coordinates) || editing;

  return (
    <section className="pd-card" aria-label="Project location">
      <div className="pd-card-head">
        <h2>Location</h2>
        {canEdit && !editing && (
          <button type="button" className="pd-small-button" onClick={startEditing}>
            {coordinates ? "Change location" : "Set location"}
          </button>
        )}
      </div>
      <p className="pd-card-sub">{name} · {location}</p>

      {showMap ? (
        <ProjectMapCanvas saved={coordinates} draft={draft} label={name} onPick={editing ? setDraft : undefined} />
      ) : (
        <p className="pd-card-empty">
          No map location has been set for this project yet.
          {canEdit ? " Use “Set location” to find the address or place the marker on the map." : " An admin, a manager or the project's contractor can set it."}
        </p>
      )}

      {coordinates && !editing && (
        <p className="pd-card-note">
          {coordinates.latitude.toFixed(5)}, {coordinates.longitude.toFixed(5)} ·{" "}
          <a href={mapLinkUrl(coordinates)} target="_blank" rel="noopener">Open in OpenStreetMap</a>
        </p>
      )}

      {editing && (
        <div className="pd-location-edit">
          <form className="pd-location-search" onSubmit={submitSearch}>
            <label>
              Search address
              <input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={300} disabled={busy !== ""} />
            </label>
            <button type="submit" className="pd-small-button" disabled={busy !== ""}>{busy === "search" ? "Searching…" : "Search"}</button>
          </form>
          {message && <p className="pd-card-note" role="status">{message}</p>}
          {results && results.length > 1 && (
            <ul className="pd-location-results">
              {results.map((place) => (
                <li key={`${place.latitude},${place.longitude}`}>
                  <button type="button" className="button-quiet" aria-pressed={draft?.latitude === place.latitude && draft?.longitude === place.longitude} onClick={() => setDraft({ latitude: place.latitude, longitude: place.longitude })}>
                    {place.display_name}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="pd-card-note">
            {draft ? `New location: ${draft.latitude.toFixed(5)}, ${draft.longitude.toFixed(5)} (not saved yet).` : "No new location chosen yet."}
            {" "}Search results and map coordinates come from © OpenStreetMap contributors.
          </p>
          {error && <p className="pd-location-error" role="alert">{error}</p>}
          <div className="pd-location-actions">
            <button type="button" className="pd-small-button" onClick={save} disabled={!draft || busy !== ""}>{busy === "save" ? "Saving…" : "Save location"}</button>
            <button type="button" className="button-quiet" onClick={cancel} disabled={busy === "save"}>Cancel</button>
          </div>
        </div>
      )}
    </section>
  );
}
