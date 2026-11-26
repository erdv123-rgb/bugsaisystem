"use client";

import "leaflet/dist/leaflet.css";
import { useEffect } from "react";
import { CircleMarker, MapContainer, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import type { Coordinates } from "@/lib/project-detail";
import { DEFAULT_MAP_VIEW, OSM_ATTRIBUTION, OSM_TILE_URL, PROJECT_ZOOM, pickedCoordinates } from "@/lib/project-location";

type Props = {
  /** The project's saved location, if any. */
  saved: Coordinates | null;
  /** A location the user is choosing (not saved yet). */
  draft: Coordinates | null;
  label: string;
  /** When given, a click on the map places the draft marker there. */
  onPick?: (coordinates: Coordinates) => void;
};

// Leaflet map with OpenStreetMap tiles (browser only; loaded by ProjectLocation without
// server rendering). Tiles load only while the map is shown, as the tile policy asks.
export default function ProjectMapCanvas({ saved, draft, label, onPick }: Props) {
  const focus = draft ?? saved;
  const center = focus ?? DEFAULT_MAP_VIEW.center;
  return (
    <MapContainer
      className="pd-leaflet"
      center={[center.latitude, center.longitude]}
      zoom={focus ? PROJECT_ZOOM : DEFAULT_MAP_VIEW.zoom}
      scrollWheelZoom={false}
      aria-label={`Map of ${label}`}
    >
      <TileLayer url={OSM_TILE_URL} attribution={OSM_ATTRIBUTION} maxZoom={19} />
      {saved && (
        <CircleMarker center={[saved.latitude, saved.longitude]} radius={9} pathOptions={{ color: "#1f3b2d", fillColor: "#2f6b4f", fillOpacity: 0.9, weight: 2 }}>
          <Tooltip>{label}</Tooltip>
        </CircleMarker>
      )}
      {draft && (
        <CircleMarker center={[draft.latitude, draft.longitude]} radius={9} pathOptions={{ color: "#8a3b12", fillColor: "#d9822b", fillOpacity: 0.9, weight: 2, dashArray: "3 3" }}>
          <Tooltip permanent direction="top">New location (not saved)</Tooltip>
        </CircleMarker>
      )}
      <FitToBox />
      {focus && <FollowMarker latitude={focus.latitude} longitude={focus.longitude} />}
      {onPick && <PickOnClick onPick={onPick} />}
    </MapContainer>
  );
}

/** Leaflet measures its box once, often before the page has finished laying out (the card was
 * narrower then), and draws tiles only for that size: the rest stayed grey. Measure again whenever
 * the box changes size. */
function FitToBox() {
  const map = useMap();
  useEffect(() => {
    const box = map.getContainer();
    const fit = () => map.invalidateSize();
    const frame = requestAnimationFrame(fit);
    const observer = new ResizeObserver(fit);
    observer.observe(box);
    return () => { cancelAnimationFrame(frame); observer.disconnect(); };
  }, [map]);
  return null;
}

/** Moves the map to the marker when it changes (for example after choosing a search result). */
function FollowMarker({ latitude, longitude }: Coordinates) {
  const map = useMap();
  useEffect(() => {
    map.setView([latitude, longitude], Math.max(map.getZoom(), PROJECT_ZOOM));
  }, [map, latitude, longitude]);
  return null;
}

function PickOnClick({ onPick }: { onPick: (coordinates: Coordinates) => void }) {
  useMapEvents({
    click(event) {
      const picked = pickedCoordinates(event.latlng.lat, event.latlng.lng);
      if (picked) onPick(picked);
    },
  });
  return null;
}
