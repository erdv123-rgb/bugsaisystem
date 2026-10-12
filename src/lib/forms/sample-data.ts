// EXAMPLE values for the form previews only. They are placeholders that show where
// extracted (OCR) values and project values will appear; they are not real project data
// and are not taken from the official sample forms.

import type { ProjectStatus, WeatherKey } from "./definitions";
import { read } from "./extracted";
import type { Extracted } from "./extracted";
import type { SwaRow } from "./swa";

// --- Project module (auto-populated fields) ---------------------------------------------

export type SampleProject = {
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

export const SAMPLE_PROJECT: SampleProject = {
  projectId: "PRJ-0000",
  title: "Sample Project (placeholder)",
  location: "Sample Location",
  projectCost: 13_810_000,
  contractor: "Sample Contractor",
  contractId: "CONTRACT-0000",
  startDate: "2026-01-26",
  completionDate: "2026-06-14",
  status: "ongoing",
};

// --- Daily Construction Logbook: example OCR result ---------------------------------------

export type EquipmentStatusKey = "operational" | "idle" | "breakdown" | "not_applicable";
export type ExtractedEquipment = { status: Extracted & { value: EquipmentStatusKey }; units: Extracted };
export type ExtractedVisitor = { name: Extracted; position: Extracted; company: Extracted; gender: Extracted };

export const EXAMPLE_LOGBOOK = {
  clNo: read("0045"),
  date: read("April 15, 2026"),
  // Hour slots: "am-7" is 7:00-8:00 A.M. (outer circle), "pm-1" is 1:00-2:00 P.M. (inner circle).
  weather: {
    "am-6": "fair", "am-7": "fair", "am-8": "fair", "am-9": "fair", "am-10": "cloudy", "am-11": "cloudy",
    "pm-0": "cloudy", "pm-1": "rainy_shower", "pm-2": "rainy_shower", "pm-3": "cloudy", "pm-4": "cloudy", "pm-5": "fair",
  } as Record<string, WeatherKey>,
  weatherConfidence: { "pm-2": 0.62 } as Record<string, number>,
  manpower: {
    "Project Engineer": read("1"),
    "Project Inspector": read("1"),
    Foreman: read("1"),
    Laborer: read("18"),
    Carpenter: read("6"),
    Mason: read("4", 0.58),
  } as Record<string, Extracted>,
  manpowerOthers: [{ name: read("Steel Man"), count: read("5") }],
  equipment: {
    Backhoe: { status: { value: "idle", confidence: 0.95 }, units: read("1") },
    "Dump Truck": { status: { value: "operational", confidence: 0.96 }, units: read("2") },
    "Concrete Vibrator": { status: { value: "breakdown", confidence: 0.71 }, units: read("1") },
    "One Bagger Mixer": { status: { value: "operational", confidence: 0.97 }, units: read("2") },
  } as Record<string, ExtractedEquipment>,
  activities: {
    "Civil/ Structural Works": [read("Pouring of footing F-1 to F-4, grid A-C"), read("Installation of column rebars, grid 1-3")],
    "Architectural Works": [read("Layout of CHB walls, ground floor")],
    "Electrical Works": [read("Temporary power line for site office", 0.66)],
  } as Record<string, Extracted[]>,
  visitors: [
    { name: read("Sample Visitor 1"), position: read("Inspector"), company: read("Sample Office"), gender: read("Female") },
    { name: read("Sample Visitor 2"), position: read("Supplier"), company: read("Sample Supplier"), gender: read("Male") },
  ] as ExtractedVisitor[],
  concerns: {
    "Issues/ Risk:": read("Afternoon rain delayed concrete curing checks."),
    "Personnel/ Equipment Constraints:": read("One concrete vibrator under repair."),
    "Mitigation/ Contingency:": read("Standby vibrator requested from supplier."),
    "Comments:": read(""),
  } as Record<string, Extracted>,
};

// --- Weekly Accomplishment Report: example OCR result --------------------------------------

export const EXAMPLE_WEEKLY = {
  warNo: read("0007"),
  periodFrom: read("April 13, 2026"),
  periodTo: read("April 19, 2026"),
  accomplishments: [
    read("Completed pouring of footings F-1 to F-8."),
    read("Installed column rebars, grid 1-3."),
    read("Started CHB wall layout, ground floor.", 0.69),
  ],
  concerns: {
    "Issues/ Risk:": read("Two rain days affected concrete works."),
    "Personnel/ Equipment Constraints:": read("One concrete vibrator under repair."),
    "Mitigation/ Contingency:": read("Added a second pouring crew on clear days."),
    "Look ahead:": read("Column pouring, grid 1-3; start CHB walls."),
  } as Record<string, Extracted>,
};

// --- Monthly Progress Report: example values ---------------------------------------------------

export const EXAMPLE_MONTHLY = {
  mprNo: read("0003"),
  asOfDate: "2026-04-30",
  revisedContractAmount: read("13,810,000.00"),
  suspensionDays: 0,
  extensionDays: 0,
  plannedPercent: 45, // from the PERT-CPM cumulative planned accomplishment
  remarks: read(""),
  concerns: {
    "Issues/ Risk:": read("Rain delays in the second and third weeks."),
    "Personnel/ Equipment Constraints:": read(""),
    "Mitigation/ Contingency:": read("Extended working hours on clear days."),
    "Remarks:": read(""),
  } as Record<string, Extracted>,
};

// --- SWA: contract items (with example quantities read from the period's records) -------------

export const SAMPLE_SWA_PERIOD = { start: "2026-04-01", end: "2026-04-30" };

export const SAMPLE_SWA_ROWS: SwaRow[] = [
  { kind: "group", label: "PART I. GENERAL REQUIREMENTS" },
  { kind: "item", itemNo: "G-01", description: "Mobilization/ Demobilization", unit: "l.s", quantity: 1, totalContractCost: 300_000, previousQty: 0.5, thisPeriodQty: 0 },
  { kind: "item", itemNo: "G-02", description: "Project Billboard", unit: "l.s", quantity: 1, totalContractCost: 10_000, previousQty: 1, thisPeriodQty: 0 },
  { kind: "item", itemNo: "G-03", description: "Occupational Safety and Health", unit: "l.s", quantity: 1, totalContractCost: 250_000, previousQty: 0.4, thisPeriodQty: 0.2 },
  { kind: "group", label: "PART II. CIVIL WORKS" },
  { kind: "item", itemNo: "C-01", description: "Clearing and Grubbing", unit: "sq.m.", quantity: 1_000, unitCost: 150, totalContractCost: 150_000, previousQty: 1_000, thisPeriodQty: 0 },
  { kind: "item", itemNo: "C-02", description: "Structure Excavation", unit: "cu.m.", quantity: 800, unitCost: 400, totalContractCost: 320_000, previousQty: 800, thisPeriodQty: 0 },
  { kind: "item", itemNo: "C-03", description: "Reinforcing Steel", unit: "kg.", quantity: 30_000, unitCost: 95, totalContractCost: 2_850_000, previousQty: 18_000, thisPeriodQty: 7_500 },
  { kind: "item", itemNo: "C-04", description: "Structural Concrete", unit: "cu.m.", quantity: 500, unitCost: 7_000, totalContractCost: 3_500_000, previousQty: 60, thisPeriodQty: 140 },
  { kind: "item", itemNo: "C-05", description: "CHB Masonry", unit: "sq.m.", quantity: 1_500, unitCost: 1_500, totalContractCost: 2_250_000, previousQty: 0, thisPeriodQty: 0 },
  { kind: "item", itemNo: "C-06", description: "Cement Plaster Finish", unit: "sq.m.", quantity: 4_000, unitCost: 250, totalContractCost: 1_000_000, previousQty: 0, thisPeriodQty: 0 },
  { kind: "group", label: "PART III. ELECTRICAL AND FINISHING WORKS" },
  { kind: "item", itemNo: "E-01", description: "Electrical Works", unit: "l.s", quantity: 1, totalContractCost: 1_200_000, previousQty: 0, thisPeriodQty: 0.1 },
  { kind: "item", itemNo: "F-01", description: "Painting Works", unit: "sq.m.", quantity: 8_000, unitCost: 247.5, totalContractCost: 1_980_000, previousQty: 0, thisPeriodQty: 0 },
];

/** Example: this-period quantities that were read with low confidence (by item no.). */
export const SWA_LOW_CONFIDENCE: Record<string, number> = { "C-04": 0.64 };

// --- PERT-CPM: example schedule (as it would be read from the contractor's PERT-CPM) ----------

export type SampleActivity = {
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

export const SAMPLE_ACTIVITIES: SampleActivity[] = [
  { code: "A", group: "PART I. GENERAL REQUIREMENTS", itemNo: "G-01", description: "Mobilization/ Demobilization", unit: "l.s", quantity: 1, unitCost: 300_000, duration: 8, predecessors: [] },
  { code: "B", group: "PART I. GENERAL REQUIREMENTS", itemNo: "G-02", description: "Project Billboard", unit: "l.s", quantity: 1, unitCost: 10_000, duration: 2, predecessors: ["A"] },
  { code: "C", group: "PART I. GENERAL REQUIREMENTS", itemNo: "G-03", description: "Occupational Safety and Health", unit: "l.s", quantity: 1, unitCost: 250_000, duration: 140, predecessors: [] },
  { code: "D", group: "PART II. CIVIL WORKS", itemNo: "C-01", description: "Clearing and Grubbing", unit: "sq.m", quantity: 1_000, unitCost: 150, duration: 10, predecessors: ["A"] },
  { code: "E", group: "PART II. CIVIL WORKS", itemNo: "C-02", description: "Structure Excavation", unit: "cu.m", quantity: 800, unitCost: 400, duration: 12, predecessors: ["D"] },
  { code: "F", group: "PART II. CIVIL WORKS", itemNo: "C-03", description: "Reinforcing Steel", unit: "kgs", quantity: 30_000, unitCost: 95, duration: 25, predecessors: ["E"] },
  { code: "G", group: "PART II. CIVIL WORKS", itemNo: "C-04", description: "Structural Concrete", unit: "cu.m", quantity: 500, unitCost: 7_000, duration: 35, predecessors: ["F"] },
  { code: "H", group: "PART II. CIVIL WORKS", itemNo: "C-05", description: "CHB Masonry", unit: "sq.m", quantity: 1_500, unitCost: 1_500, duration: 20, predecessors: ["G"] },
  { code: "I", group: "PART II. CIVIL WORKS", itemNo: "C-06", description: "Cement Plaster Finish", unit: "sq.m", quantity: 4_000, unitCost: 250, duration: 15, predecessors: ["H"] },
  { code: "J", group: "PART III. ELECTRICAL AND FINISHING WORKS", itemNo: "E-01", description: "Electrical Works", unit: "l.s", quantity: 1, unitCost: 1_200_000, duration: 30, predecessors: ["G"] },
  { code: "K", group: "PART III. ELECTRICAL AND FINISHING WORKS", itemNo: "F-01", description: "Painting Works", unit: "sq.m", quantity: 8_000, unitCost: 247.5, duration: 15, predecessors: ["I", "J"] },
];

/** Example: durations read with low confidence from the contractor's PERT-CPM (by activity code). */
export const PERT_LOW_CONFIDENCE: Record<string, number> = { J: 0.7 };

export type SampleResource = { name: string; count: number; startDay: number; days: number };

export const SAMPLE_MANPOWER: SampleResource[] = [
  { name: "Construction Foreman", count: 1, startDay: 0, days: 140 },
  { name: "Safety Officer", count: 1, startDay: 0, days: 140 },
  { name: "Carpenter", count: 6, startDay: 30, days: 60 },
  { name: "Mason", count: 10, startDay: 55, days: 70 },
  { name: "Steel Man", count: 5, startDay: 30, days: 25 },
  { name: "Electrician", count: 4, startDay: 90, days: 30 },
  { name: "Painter", count: 6, startDay: 125, days: 15 },
  { name: "Laborer", count: 25, startDay: 0, days: 140 },
];

export const SAMPLE_EQUIPMENT: SampleResource[] = [
  { name: "Backhoe", count: 1, startDay: 8, days: 22 },
  { name: "Dump Truck", count: 2, startDay: 8, days: 22 },
  { name: "One Bagger Mixer", count: 2, startDay: 55, days: 70 },
  { name: "Concrete Vibrator", count: 2, startDay: 55, days: 35 },
  { name: "Bar Cutter", count: 1, startDay: 30, days: 25 },
  { name: "Minor Tools", count: 5, startDay: 0, days: 140 },
];
