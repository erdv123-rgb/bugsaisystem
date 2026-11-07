// Server-side only: forwards requests to the RAG backend and attaches the API key
// and the signed-in user's session token, so neither ever ships to the browser.
// Import this only from route handlers.
import { cookies, headers as requestHeaders } from "next/headers";
import { clientIpFrom, clientUserAgent } from "@/lib/client-ip";

export const SESSION_COOKIE = "rag_session";
// Short-lived cookie holding the signed Google sign-in transaction (state, nonce, PKCE).
export const OAUTH_COOKIE = "rag_oauth";
export const OAUTH_COOKIE_PATH = "/api/auth/google";
// Short-lived cookie holding the signed "create your password" token after a first
// Google sign-in. It allows only creating the first password for that one account.
export const SETUP_COOKIE = "rag_setup";
export const SETUP_COOKIE_PATH = "/api/auth/password-setup";
const DEFAULT_SESSION_SECONDS = 12 * 60 * 60;

/** Cookie settings for the application session (same for every sign-in method). */
export function sessionCookieOptions(request: Request, maxAge: unknown) {
  return {
    httpOnly: true, // page scripts can never read the session token
    sameSite: "strict" as const,
    secure: new URL(request.url).protocol === "https:",
    path: "/",
    maxAge: typeof maxAge === "number" && maxAge > 0 ? maxAge : DEFAULT_SESSION_SECONDS,
  };
}

const backendUrl = (process.env.BACKEND_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

// Uploads (PERT-CPM import, logbook reading by the AI model) can take minutes.
// Node's built-in fetch stops waiting for response headers after 5 minutes anyway,
// so the upload timeout matches that limit.
export const TIMEOUTS = {
  default: 30_000,
  query: 120_000,
  upload: 300_000,
} as const;

const GENERIC_ERROR = "The server ran into a problem. Please try again in a moment.";
const UNAVAILABLE = "The document service is unavailable. Please try again later.";
const TIMEOUT_DEFAULT = "The document service took too long to respond. Please try again.";
export const TIMEOUT_UPLOAD =
  "Processing is taking longer than expected. The document may still finish indexing in the background, so reload the page in a few minutes before uploading it again.";

type ProxyOptions = {
  /** Forward the user's session token (default true). */
  auth?: boolean;
  timeoutMs?: number;
  timeoutMessage?: string;
};

export async function getSessionToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value;
}

/** The browser's IP and User-Agent for the backend's audit log and sign-in limit (Stage 7). */
async function setClientHeaders(headers: Headers): Promise<void> {
  const incoming = await requestHeaders();
  const ip = clientIpFrom(incoming.get("x-forwarded-for"), incoming.get("x-real-ip"));
  const agent = clientUserAgent(incoming.get("user-agent"));
  if (ip) headers.set("X-Client-IP", ip);
  if (agent) headers.set("X-Client-User-Agent", agent);
}

function isTimeout(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  if (error.name === "TimeoutError" || error.name === "AbortError") return true;
  const code = (error.cause as { code?: unknown } | undefined)?.code;
  return code === "UND_ERR_HEADERS_TIMEOUT" || code === "UND_ERR_BODY_TIMEOUT";
}

export async function proxyToBackend(path: string, init: RequestInit = {}, options: ProxyOptions = {}): Promise<Response> {
  const { auth = true, timeoutMs = TIMEOUTS.default, timeoutMessage = TIMEOUT_DEFAULT } = options;
  const headers = new Headers(init.headers);
  const apiKey = process.env.API_KEY;
  if (apiKey) headers.set("X-API-Key", apiKey);
  await setClientHeaders(headers);
  if (auth) {
    const token = await getSessionToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
  }

  try {
    const response = await fetch(`${backendUrl}${path}`, {
      ...init,
      headers,
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    const body = await response.text();
    const contentType = response.headers.get("Content-Type") ?? "";

    // The backend returns JSON errors. Anything else on a server error (for example a
    // proxy's HTML error page) is replaced so internal details never reach the browser.
    if (response.status >= 500 && !contentType.includes("application/json")) {
      return Response.json({ detail: GENERIC_ERROR }, { status: response.status });
    }
    return new Response(body, {
      status: response.status,
      headers: { "Content-Type": contentType || "application/json" },
    });
  } catch (error) {
    if (isTimeout(error)) {
      return Response.json({ detail: timeoutMessage }, { status: 504 });
    }
    console.error(`Backend request to ${path} failed:`, error instanceof Error ? error.message : "unknown error");
    return Response.json({ detail: UNAVAILABLE }, { status: 502 });
  }
}

/**
 * The bytes of a stored file, for drawing it on the server (for example a project's PERT-CPM
 * Excel file), with the same API key and session as proxyToBackend; null when the backend
 * refuses or cannot be reached.
 */
export async function fetchFileFromBackend(path: string): Promise<Buffer | null> {
  const headers = new Headers();
  const apiKey = process.env.API_KEY;
  if (apiKey) headers.set("X-API-Key", apiKey);
  const token = await getSessionToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  try {
    const response = await fetch(`${backendUrl}${path}`, { headers, cache: "no-store", signal: AbortSignal.timeout(TIMEOUTS.query) });
    if (!response.ok) return null;
    return Buffer.from(await response.arrayBuffer());
  } catch (error) {
    console.error(`Backend request to ${path} failed:`, error instanceof Error ? error.message : "unknown error");
    return null;
  }
}

/**
 * Streams a stored file (for example a project's PERT-CPM) from the backend unchanged,
 * with the same API key and session as proxyToBackend. Errors are returned like
 * proxyToBackend's JSON errors.
 */
export async function proxyFileFromBackend(path: string): Promise<Response> {
  const headers = new Headers();
  const apiKey = process.env.API_KEY;
  if (apiKey) headers.set("X-API-Key", apiKey);
  await setClientHeaders(headers);
  const token = await getSessionToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  try {
    const response = await fetch(`${backendUrl}${path}`, { headers, cache: "no-store", signal: AbortSignal.timeout(TIMEOUTS.query) });
    if (!response.ok) {
      const contentType = response.headers.get("Content-Type") ?? "";
      if (!contentType.includes("application/json")) {
        return Response.json({ detail: response.status >= 500 ? GENERIC_ERROR : "The file could not be loaded." }, { status: response.status });
      }
      return new Response(await response.text(), { status: response.status, headers: { "Content-Type": contentType } });
    }
    const out = new Headers({ "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store" });
    for (const name of ["Content-Type", "Content-Disposition", "Content-Length"]) {
      const value = response.headers.get(name);
      if (value) out.set(name, value);
    }
    return new Response(response.body, { status: 200, headers: out });
  } catch (error) {
    if (isTimeout(error)) return Response.json({ detail: TIMEOUT_DEFAULT }, { status: 504 });
    console.error(`Backend request to ${path} failed:`, error instanceof Error ? error.message : "unknown error");
    return Response.json({ detail: UNAVAILABLE }, { status: 502 });
  }
}
