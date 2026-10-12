// Run with: npm test   (Node 22.18+ runs the TypeScript module directly)
import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";

import {
  NETWORK_ERROR_MESSAGE,
  SERVER_ERROR_MESSAGE,
  errorMessageFromBody,
  requestJson,
} from "../../src/lib/api-client.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function mockFetch(body, init) {
  globalThis.fetch = async () => new Response(body, init);
}

describe("errorMessageFromBody", () => {
  it("uses the detail of a backend JSON error", () => {
    const body = JSON.stringify({ detail: "File type .exe not allowed." });
    assert.equal(errorMessageFromBody(400, body, "Upload failed."), "File type .exe not allowed.");
  });

  it("never shows a plain-text server error", () => {
    const body = "Internal Server Error at /srv/app/main.py password=secret";
    const message = errorMessageFromBody(500, body, "Query failed.");
    assert.equal(message, SERVER_ERROR_MESSAGE);
    assert.ok(!message.includes("secret"));
  });

  it("never shows an HTML error page", () => {
    assert.equal(errorMessageFromBody(502, "<html><body>Bad gateway</body></html>", "x"), SERVER_ERROR_MESSAGE);
    assert.equal(errorMessageFromBody(400, "<html>oops</html>", "Upload failed."), "Upload failed.");
  });

  it("turns FastAPI validation errors into readable text", () => {
    const body = JSON.stringify({
      detail: [
        { loc: ["body", "query"], msg: "String should have at least 1 character", type: "string_too_short" },
        { loc: ["body", "file_id"], msg: "Input should be a valid UUID", type: "uuid_parsing" },
      ],
    });
    const message = errorMessageFromBody(422, body, "Query failed.");
    assert.equal(message, "Question: String should have at least 1 character Document: Input should be a valid UUID");
    assert.ok(!message.includes("[object Object]"));
  });

  it("falls back when the detail has an unexpected shape", () => {
    assert.equal(errorMessageFromBody(400, JSON.stringify({ detail: { nested: true } }), "Upload failed."), "Upload failed.");
    assert.equal(errorMessageFromBody(400, JSON.stringify({ detail: [{}, 5, null] }), "Upload failed."), "Upload failed.");
    assert.equal(errorMessageFromBody(401, "", "x"), "Please sign in to continue.");
  });

  it("shortens very long messages", () => {
    const message = errorMessageFromBody(400, JSON.stringify({ detail: "x".repeat(1000) }), "x");
    assert.ok(message.length <= 300);
  });
});

describe("requestJson", () => {
  it("returns parsed data on success", async () => {
    mockFetch(JSON.stringify({ answer: "ok", contexts: [] }), { status: 200 });
    assert.deepEqual(await requestJson("/api/query", undefined, "x"), { ok: true, data: { answer: "ok", contexts: [] } });
  });

  it("returns a readable message for a JSON error", async () => {
    mockFetch(JSON.stringify({ detail: "Document not found." }), { status: 404 });
    assert.deepEqual(await requestJson("/api/query", undefined, "x"), { ok: false, status: 404, message: "Document not found." });
  });

  it("returns a readable message for a plain-text error", async () => {
    mockFetch("Internal Server Error", { status: 500, headers: { "Content-Type": "text/plain" } });
    assert.deepEqual(await requestJson("/api/query", undefined, "x"), { ok: false, status: 500, message: SERVER_ERROR_MESSAGE });
  });

  it("handles network errors without throwing", async () => {
    globalThis.fetch = async () => {
      throw new TypeError("fetch failed");
    };
    assert.deepEqual(await requestJson("/api/query", undefined, "x"), { ok: false, status: 0, message: NETWORK_ERROR_MESSAGE });
  });

  it("handles a successful response that is not JSON", async () => {
    mockFetch("<html>hello</html>", { status: 200 });
    const result = await requestJson("/api/query", undefined, "x");
    assert.equal(result.ok, false);
    assert.match(result.message, /unexpected response/);
  });
});
