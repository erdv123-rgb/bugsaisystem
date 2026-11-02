import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { memorandumSummary, parseMemorandum } from "../../src/lib/memoranda.ts";
import { confirmsDeletion, deletionPrompt, deletionSummary, userDeletionUrl } from "../../src/lib/user-deletion.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

describe("deleting a user account (admin console)", () => {
  it("is confirmed only by typing the exact username", () => {
    assert.equal(confirmsDeletion("pedro", "pedro"), true);
    assert.equal(confirmsDeletion("  pedro ", "pedro"), true);
    for (const typed of [null, "", "Pedro", "pedr", "yes"]) assert.equal(confirmsDeletion(typed, "pedro"), false, String(typed));
  });

  it("says what is removed, what is kept, and that deactivating only suspends", () => {
    const prompt = deletionPrompt("pedro");
    assert.match(prompt, /^Delete the account "pedro"\?/);
    assert.match(prompt, /memberships, notifications, sessions and personal documents are removed/);
    assert.match(prompt, /project history \(files, schedules, logbooks, progress, letters\) stays with the username/);
    assert.match(prompt, /Deactivate the account instead to only suspend it/);
    assert.match(prompt, /Type pedro to confirm\.$/);
  });

  it("reports what was removed", () => {
    assert.equal(
      deletionSummary("pedro", { memberships: 1, notifications: 2, letters_kept: 1, documents: 0 }),
      "Deleted pedro: 1 membership, 2 notifications, 1 letter kept, 0 personal documents.",
    );
  });

  it("is sent to this app's admin route with the typed username, and never offered for one's own account", () => {
    assert.equal(userDeletionUrl("juan dela cruz"), "/api/admin/users/juan%20dela%20cruz");
    const route = source("src/app/api/admin/users/[username]/route.ts");
    assert.match(route, /export async function DELETE\(/);
    assert.match(route, /proxyToBackend\(`\/api\/v1\/admin\/users\/\$\{encodeURIComponent\(username\)\}`, \{\s*method: "DELETE"/);
    const console = source("src/components/AdminConsole.tsx");
    assert.match(console, /if \(!confirmsDeletion\(typed, user\.username\)\) \{/);
    assert.match(console, /body: JSON\.stringify\(\{ confirm_username: typed\.trim\(\) \}\)/);
    assert.match(console, /\{!isSelf && \(\s*<button type="button" className="button-quiet admin-delete-user"/);
    // Deactivate stays next to it.
    assert.match(console, /\{user\.is_active \? "Deactivate" : "Activate"\}/);
  });

  it("keeps the username of a deleted recipient on a sent memorandum", () => {
    // The backend clears recipient_id and recipient_name; the username stays (project history).
    const sent = parseMemorandum({
      id: "22222222-2222-4222-8222-222222222222", kind: "catch_up_plan", status: "sent", recipient_id: null, recipient_name: null,
      recipient_username: "pedro", subject: "Catch-up Plan Memorandum, PRJ-1", facts: [],
    });
    assert.equal(memorandumSummary(sent), "Sent · Catch-up Plan Memorandum, PRJ-1 · to pedro");
  });
});
