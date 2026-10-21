// Deleting a user account from the admin console (DELETE /api/v1/admin/users/{username}).
// The admin types the username to confirm; the backend checks it again, refuses one's own
// account and the last active administrator, and keeps all project history. No imports at
// runtime, so it is unit-tested.

export function userDeletionUrl(username: string): string {
  return `/api/admin/users/${encodeURIComponent(username)}`;
}

/** The question shown before deleting; the admin answers by typing the username. */
export function deletionPrompt(username: string): string {
  return (
    `Delete the account "${username}"? Its project memberships, notifications, sessions and personal documents are removed; ` +
    `project history (files, schedules, logbooks, progress, letters) stays with the username. This cannot be undone. ` +
    `Deactivate the account instead to only suspend it.\n\nType ${username} to confirm.`
  );
}

/** True only when exactly the username was typed (surrounding spaces ignored). */
export function confirmsDeletion(typed: string | null, username: string): boolean {
  return typed !== null && typed.trim() === username;
}

/** "Deleted pedro: 1 membership, 1 notification, 1 letter kept, 0 documents." */
export function deletionSummary(username: string, counts: Record<string, number>): string {
  const part = (key: string, one: string, many: string) => `${counts[key] ?? 0} ${(counts[key] ?? 0) === 1 ? one : many}`;
  return `Deleted ${username}: ${part("memberships", "membership", "memberships")}, ${part("notifications", "notification", "notifications")}, ${part("letters_kept", "letter kept", "letters kept")}, ${part("documents", "personal document", "personal documents")}.`;
}
