// "Statement of Time Elapsed and Work Accomplished" (Monthly Progress Report).
// These follow the usual government contract convention and are still TO BE CONFIRMED
// with the Engineering and Construction Office. No imports, so the tests can load it.

const DAY_MS = 24 * 60 * 60 * 1000;

function dayNumber(isoDate: string): number {
  const [year, month, day] = isoDate.split("-").map(Number);
  return Math.round(Date.UTC(year, month - 1, day) / DAY_MS);
}

function addDays(isoDate: string, days: number): string {
  return new Date((dayNumber(isoDate) + days) * DAY_MS).toISOString().slice(0, 10);
}

function calendarDaysInclusive(startIso: string, endIso: string): number {
  return dayNumber(endIso) - dayNumber(startIso) + 1;
}

export type TimeElapsedInput = {
  effectivityDate: string; // Contract Effectivity Date
  originalContractDays: number; // original contract time, calendar days
  extensionDays: number; // Approved Contract Time Extensions
  suspensionDays: number; // Shutdown Time due to Suspension
  asOfDate: string; // Reporting Period as of
  plannedPercent: number; // Planning Accomplishment (from the PERT-CPM)
  actualPercent: number; // Total accomplishment to date (from the SWA)
};

export type TimeElapsed = {
  revisedContractDays: number;
  originalExpiryDate: string;
  revisedExpiryDate: string;
  contractTimeElapsed: number;
  calendarDaysElapsed: number;
  percentTimeElapsed: number;
  slippage: number;
};

export function computeTimeElapsed(input: TimeElapsedInput): TimeElapsed {
  const revisedContractDays = input.originalContractDays + input.extensionDays;
  const calendarDaysElapsed = Math.max(0, calendarDaysInclusive(input.effectivityDate, input.asOfDate));
  const contractTimeElapsed = Math.max(0, calendarDaysElapsed - input.suspensionDays);
  return {
    revisedContractDays,
    originalExpiryDate: addDays(input.effectivityDate, input.originalContractDays - 1),
    revisedExpiryDate: addDays(input.effectivityDate, revisedContractDays + input.suspensionDays - 1),
    contractTimeElapsed,
    calendarDaysElapsed,
    percentTimeElapsed: revisedContractDays > 0 ? (contractTimeElapsed / revisedContractDays) * 100 : 0,
    // Positive = ahead of schedule, negative = behind.
    slippage: input.actualPercent - input.plannedPercent,
  };
}
