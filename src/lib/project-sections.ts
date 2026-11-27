// Which project sections a role sees: the same rules as before (the backend checks again).
// Shared by the project layout (the sidebar) and the project page (which section it shows).
import { canViewLogbooks } from "./daily-logbooks";
import { canViewMemoranda } from "./memoranda";
import { canViewMonthlyReports } from "./monthly-reports";
import { projectNavGroups } from "./section-nav";
import type { SectionGroup } from "./section-nav";
import { canUploadSwa } from "./swa-uploads";
import { canViewWeeklyReports } from "./weekly-reports";

export function projectGroupsFor(role: string): SectionGroup[] {
  return projectNavGroups({
    swa: canUploadSwa(role),
    memoranda: canViewMemoranda(role),
    reports: canViewWeeklyReports(role) || canViewMonthlyReports(role),
    siteLogs: canViewLogbooks(role),
  });
}
