// Data that will be placed on the official forms: project values from the Project module
// and values extracted (OCR) from a scanned form. A form with no data is shown blank.

import type { ProjectStatus, WeatherKey } from "./definitions";
import type { Extracted } from "./extracted";
import type { SwaRow } from "./swa";

// --- Project module (auto-populated fields) ---------------------------------------------

export type FormProject = {
  projectId: string;
  title: string;
  location: string;
  projectCost: number;
  contractor: string;
  contractId: string;
  startDate: string;
  completionDate: string;
  status: ProjectStatus;
};

// --- Daily Construction Logbook ----------------------------------------------------------

export type EquipmentStatusKey = "operational" | "idle" | "breakdown" | "not_applicable";
export type ExtractedEquipment = { status: Extracted & { value: EquipmentStatusKey }; units: Extracted };
export type ExtractedEquipmentOther = ExtractedEquipment & { name: Extracted };
export type ExtractedVisitor = { name: Extracted; position: Extracted; company: Extracted; gender: Extracted };

export type LogbookData = {
  clNo: Extracted;
  date: Extracted;
  /** Hour slots: "am-7" is 7:00-8:00 A.M. (outer circle), "pm-1" is 1:00-2:00 P.M. (inner circle). */
  weather: Record<string, WeatherKey>;
  weatherConfidence: Record<string, number>;
  /** True when the clock could not be read automatically: the weather must be checked against the scan. */
  weatherUnread?: boolean;
  manpower: Record<string, Extracted>;
  manpowerOthers: { name: Extracted; count: Extracted }[];
  equipment: Record<string, ExtractedEquipment>;
  /** Equipment written under "Others (Specify):" and the blank rows below it. */
  equipmentOthers?: ExtractedEquipmentOther[];
  activities: Record<string, Extracted[]>;
  visitors: ExtractedVisitor[];
  concerns: Record<string, Extracted>;
};

// --- Weekly Accomplishment Report --------------------------------------------------------

export type WeeklyData = {
  warNo: Extracted;
  periodFrom: Extracted;
  periodTo: Extracted;
  accomplishments: Extracted[];
  concerns: Record<string, Extracted>;
};

// --- Monthly Progress Report -------------------------------------------------------------

export type MonthlyData = {
  mprNo: Extracted;
  asOfDate: string;
  revisedContractAmount: Extracted;
  suspensionDays: number;
  extensionDays: number;
  /** From the PERT-CPM cumulative planned accomplishment. */
  plannedPercent: number;
  remarks: Extracted;
  concerns: Record<string, Extracted>;
};

// --- SWA -----------------------------------------------------------------------------------

export type SwaData = {
  period: { start: string; end: string };
  rows: SwaRow[];
  /** Confidence of this-period quantities read with low confidence, by item no. */
  lowConfidence: Record<string, number>;
};

// --- PERT-CPM ------------------------------------------------------------------------------

export type PertActivity = {
  code: string;
  group: string;
  itemNo: string;
  description: string;
  unit: string;
  quantity: number;
  unitCost: number;
  duration: number;
  predecessors: string[];
};

export type PertResource = { name: string; count: number; startDay: number; days: number };

export type PertData = {
  activities: PertActivity[];
  /** Durations read with low confidence, by activity code. */
  lowConfidence: Record<string, number>;
  manpower: PertResource[];
  equipment: PertResource[];
};
