import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { AUTH_ERROR_MESSAGES, authErrorMessage, normalizeAuthErrorCode } from "../../src/lib/auth-errors.ts";

describe("auth error codes", () => {
  it("maps every known code to its message", () => {
    for (const [code, message] of Object.entries(AUTH_ERROR_MESSAGES)) {
      assert.equal(authErrorMessage(code), message);
    }
  });

  it("covers the backend's Google sign-in error codes", () => {
    for (const code of ["invalid_state", "google_failed", "google_unavailable", "email_unavailable", "account_conflict", "account_inactive", "google_not_configured", "google_cancelled"]) {
      assert.ok(Object.hasOwn(AUTH_ERROR_MESSAGES, code), code);
    }
  });

  it("never echoes unknown or injected text from the URL", () => {
    for (const value of ["<script>alert(1)</script>", "constructor", "__proto__", "toString", "", null, 42, undefined]) {
      assert.equal(normalizeAuthErrorCode(value), "google_failed");
      assert.equal(authErrorMessage(value), AUTH_ERROR_MESSAGES.google_failed);
    }
  });
});
