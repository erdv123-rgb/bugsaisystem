import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Every project (the backend allows only admins and managers).
export async function GET() {
  return proxyToBackend("/api/v1/projects");
}

// Create a project (the backend allows only admins and managers and validates the fields).
export async function POST(request: Request) {
  return proxyToBackend("/api/v1/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
