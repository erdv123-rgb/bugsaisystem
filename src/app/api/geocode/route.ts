import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Search a city or place for general weather (OpenStreetMap Nominatim through the backend,
// which keeps to its usage policy). Nothing is saved.
export async function GET(request: Request) {
  const query = (new URL(request.url).searchParams.get("q") ?? "").slice(0, 300);
  return proxyToBackend(`/api/v1/geocode?${new URLSearchParams({ q: query })}`, {}, { timeoutMs: 20_000 });
}
