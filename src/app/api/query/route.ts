import { proxyToBackend, TIMEOUTS } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  return proxyToBackend(
    "/api/v1/query",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
    },
    { timeoutMs: TIMEOUTS.query },
  );
}
