// Rules of the project location map (no framework imports, so they are unit-tested).
// The map only ever shows the PROJECT's stored coordinates or a place the user picked;
// it never uses the device location and never guesses coordinates.
import type { Coordinates } from "./project-detail";

/** OpenStreetMap's standard tiles and the attribution their usage policy requires. */
export const OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const OSM_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

/** Where the map opens when the project has no location yet (the Philippines; no marker). */
export const DEFAULT_MAP_VIEW = { center: { latitude: 12.8797, longitude: 121.774 }, zoom: 5 } as const;
export const PROJECT_ZOOM = 16;

export type GeocodePlace = { display_name: string; latitude: number; longitude: number };

/** Who is offered "Set location" (and the coordinates when creating a project): managers only.
 *  The backend checks again (PROJECT_LOCATION_EDITOR_ROLES). */
export function canEditProjectLocation(role: string): boolean {
  return role === "manager";
}

export function isValidCoordinates(value: { latitude: unknown; longitude: unknown } | null): value is Coordinates {
  if (!value) return false;
  const { latitude, longitude } = value;
  return typeof latitude === "number" && typeof longitude === "number" && Number.isFinite(latitude) && Number.isFinite(longitude) && Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180;
}

/** Six decimals (about 10 cm), the precision the backend stores. */
export function roundCoordinates({ latitude, longitude }: Coordinates): Coordinates {
  return { latitude: Number(latitude.toFixed(6)), longitude: Number(longitude.toFixed(6)) };
}

/** A map click; longitudes outside -180..180 (after panning around the world) are wrapped back. */
export function pickedCoordinates(latitude: number, longitude: number): Coordinates | null {
  const wrapped = ((((longitude + 180) % 360) + 360) % 360) - 180;
  const picked = { latitude, longitude: wrapped };
  return isValidCoordinates(picked) ? roundCoordinates(picked) : null;
}

/** What to tell the user after an address search. Nothing is saved automatically. */
export function geocodeMessage(results: GeocodePlace[]): string {
  if (results.length === 0) return "No matching place was found for this address. Click the map to place the marker at the construction site.";
  if (results.length === 1) return "One matching place was found. Check that the marker is on the construction site, then save.";
  return "Several places match this address. Choose the right one, or click the map to place the marker yourself, then save.";
}

export function locationUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/location`;
}

export function geocodeUrl(projectId: string, query: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/geocode?${new URLSearchParams({ q: query })}`;
}
