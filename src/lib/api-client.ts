// Browser-side helpers for calling this app's own /api routes.
// Every failure (JSON error, plain-text error, validation error, network error)
// becomes a short readable message. Raw server text is never shown, because it
// could contain HTML or internal details.

export const NETWORK_ERROR_MESSAGE = "Could not reach the server. Check your connection and try again.";
export const SERVER_ERROR_MESSAGE = "The server ran into a problem. Please try again in a moment.";
const UNEXPECTED_RESPONSE_MESSAGE = "The server sent an unexpected response. Please try again.";
const MAX_MESSAGE_LENGTH = 300;

const FIELD_LABELS: Record<string, string> = {
  query: "Question",
  file: "Document",
  file_id: "Document",
  username: "Username",
  password: "Password",
};

export type ApiResult<T> = { ok: true; data: T } | { ok: false; status: number; message: string };

function fieldLabel(loc: unknown): string | undefined {
  if (!Array.isArray(loc)) return undefined;
  const field = loc.filter((part) => typeof part === "string" && part !== "body").at(-1);
  if (typeof field !== "string") return undefined;
  return FIELD_LABELS[field] ?? field.replace(/_/g, " ");
}

function describeIssue(issue: unknown): string | undefined {
  if (typeof issue === "string") return issue;
  if (!issue || typeof issue !== "object") return undefined;
  const { loc, msg } = issue as { loc?: unknown; msg?: unknown };
  if (typeof msg !== "string" || !msg.trim()) return undefined;
  const label = fieldLabel(loc);
  return label ? `${label}: ${msg}` : msg;
}

function messageForStatus(status: number, fallback: string): string {
  if (status === 401) return "Please sign in to continue.";
  if (status === 403) return "You do not have permission to do that.";
  if (status === 404) return "The requested item was not found.";
  if (status === 413) return "The file is too large to upload.";
  if (status === 504) return "The server took too long to respond. Please try again.";
  if (status >= 500) return SERVER_ERROR_MESSAGE;
  return fallback;
}

function truncate(message: string): string {
  return message.length > MAX_MESSAGE_LENGTH ? `${message.slice(0, MAX_MESSAGE_LENGTH - 1)}…` : message;
}

/** Turn an error response body into a readable message. */
export function errorMessageFromBody(status: number, bodyText: string, fallback: string): string {
  let data: unknown;
  try {
    data = JSON.parse(bodyText);
  } catch {
    return messageForStatus(status, fallback);
  }

  const detail = data && typeof data === "object" ? (data as { detail?: unknown }).detail : undefined;
  if (typeof detail === "string" && detail.trim()) return truncate(detail.trim());
  if (Array.isArray(detail)) {
    const messages = detail.map(describeIssue).filter((m): m is string => Boolean(m));
    if (messages.length) return truncate(messages.join(" "));
  }
  return messageForStatus(status, fallback);
}

/** Call an /api route and return parsed JSON or a readable error. Never throws. */
export async function requestJson<T>(input: string, init: RequestInit | undefined, fallback: string): Promise<ApiResult<T>> {
  let response: Response;
  try {
    response = await fetch(input, init);
  } catch {
    return { ok: false, status: 0, message: NETWORK_ERROR_MESSAGE };
  }

  let text = "";
  try {
    text = await response.text();
  } catch {
    return { ok: false, status: response.status, message: NETWORK_ERROR_MESSAGE };
  }

  if (!response.ok) {
    return { ok: false, status: response.status, message: errorMessageFromBody(response.status, text, fallback) };
  }
  try {
    return { ok: true, data: JSON.parse(text) as T };
  } catch {
    return { ok: false, status: response.status, message: UNEXPECTED_RESPONSE_MESSAGE };
  }
}
