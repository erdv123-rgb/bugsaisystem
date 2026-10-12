import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

const COORDINATE = /^-?\d{1,3}(\.\d{1,8})?$/;

// General weather for a location the user chose (Open-Meteo through the backend). It is
// never a construction site's location.
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const latitude = params.get("latitude") ?? "";
  const longitude = params.get("longitude") ?? "";
  if (!COORDINATE.test(latitude) || !COORDINATE.test(longitude)) {
    return Response.json({ detail: "Choose a location first." }, { status: 422 });
  }
  return proxyToBackend(`/api/v1/weather?${new URLSearchParams({ latitude, longitude })}`, {}, { timeoutMs: 15_000 });
}
