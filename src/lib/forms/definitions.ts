// Structure taken from the official ECO forms (the source of truth): form list, fixed
// row lists, legends and signatory positions. Values come from OCR, the project or the
// system; only signatory names are supplied by a person.

export type FormPreview = { slug: string; name: string; code: string | null; description: string };

export const FORM_PREVIEWS: FormPreview[] = [
  { slug: "daily-logbook", name: "Daily Construction Logbook Sheet", code: "SD-ECO-ECO-008, Rev. 00", description: "Weather, manpower, equipment, construction activities, visitors and concerns for one day." },
  { slug: "weekly-report", name: "Weekly Accomplishment Report", code: "SD-ECO-ECO-009, Rev. 00", description: "Major accomplishments, concerns and look-ahead for the reporting week, with photos." },
  { slug: "monthly-report", name: "Monthly Progress Report", code: null, description: "Statement of time elapsed and work accomplished (planned from the PERT-CPM, actual from the monthly SWA) and photos." },
  { slug: "swa", name: "Statement of Work Accomplished", code: null, description: "Item-by-item quantities, accomplishment percentages and cost for the reporting period." },
  { slug: "pert-cpm", name: "PERT-CPM", code: null, description: "Activity network, bar chart schedule, critical path and planned accomplishment (S-curve)." },
];

export type ProjectStatus = "planning" | "ongoing" | "on_hold" | "completed" | "cancelled";

/** The forms have three statuses. on_hold is shown as Suspended; planning/cancelled mark none. */
export const FORM_STATUSES = [
  { label: "Ongoing", statuses: ["ongoing"] },
  { label: "Completed", statuses: ["completed"] },
  { label: "Suspended", statuses: ["on_hold"] },
] as const;

export function statusMarked(status: ProjectStatus, index: number): boolean {
  return (FORM_STATUSES[index].statuses as readonly string[]).includes(status);
}

export const CONCERNS = {
  logbook: ["Issues/ Risk:", "Personnel/ Equipment Constraints:", "Mitigation/ Contingency:", "Comments:"],
  weekly: ["Issues/ Risk:", "Personnel/ Equipment Constraints:", "Mitigation/ Contingency:", "Look ahead:"],
  monthly: ["Issues/ Risk:", "Personnel/ Equipment Constraints:", "Mitigation/ Contingency:", "Remarks:"],
};

// --- Daily Construction Logbook Sheet -----------------------------------------------------

export const WEATHER_CONDITIONS = [
  { key: "fair", legend: "Fair", color: "#ffff00" },
  { key: "cloudy", legend: "Cloudy", color: "#008000" },
  { key: "rainy_shower", legend: "Rainy Shower", color: "#0070c0" },
  { key: "heavy_rain", legend: "Heavy Rain", color: "#c00000" },
] as const;

export type WeatherKey = (typeof WEATHER_CONDITIONS)[number]["key"];

/** Manpower rows in the printed order (left column, then right column). */
export const MANPOWER_LEFT = [
  "Project Manager", "Project Engineer", "Materials Engineer", "Project Inspector", "Survey Engineer",
  "Architect", "Civil Engineer", "Electrical Engineer", "Electronics Engineer", "Mechanical Engineer",
  "Master Plumber",
];
export const MANPOWER_RIGHT = [
  "Foreman", "Driver", "Heavy Equipment Operator", "Laborer", "Mechanic", "Auto Electrician",
  "Laboratory Technician", "Carpenter", "Mason",
];

/** Equipment status marks printed in the legend: ✓ Operational, (blank) Idle, x Breakdown, N/A. */
export const EQUIPMENT_STATUS_MARK = { operational: "✓", idle: "", breakdown: "x", not_applicable: "N/A" } as const;

export const EQUIPMENT_LEFT = [
  "Bulldozer", "Backhoe", "Backhoe with Breaker", "Payloader", "Dump Truck", "Water Truck", "Concrete Paver",
  "Vibratory Roller", "Batching Plant, Concrete/ Asphalt", "Concrete Vibrator", "Screeder", "One Bagger Mixer",
  "Plate Compactor", "Welding Machine",
];
export const EQUIPMENT_RIGHT = [
  "Asphalt Paver", "Asphalt Distributor", "Air Compressor", "Tandem Roller", "Pneumatic Roller",
  "Electric Generator", "Concrete Cutter", "Crawler Crane", "Submersible Pump", "Material Testing Equipment",
];

/** Construction Activities blocks in the printed order: [left, right] per row. */
export const ACTIVITY_CATEGORY_PAIRS: [string, string][] = [
  ["Architectural Works", "Civil/ Structural Works"],
  ["Electrical Works", "Electronic Works"],
  ["Plumbing/ Sanitary Works", "Mechanical Works"],
  ["Accessibility Features", "Interior Design Works"],
];

export const VISITOR_GENDERS = ["Male", "Female", "Non-Binary", "Prefer not to say"];

// --- Signatories ------------------------------------------------------------------------------
// The position is printed on the form and never changes; only the person's name is supplied.

export type SignatoryRole = { key: string; position: string };

export const SIGNATORY_ROLES = {
  siteEngineer: { key: "siteEngineer", position: "Site Engineer" },
  piuHead: { key: "piuHead", position: "Head, Project Implementation Unit of ECO" },
  ecoDirector: { key: "ecoDirector", position: "Director, Engineering and Construction Office" },
  vpAdminFinance: { key: "vpAdminFinance", position: "VP for Administration and Finance" },
  president: { key: "president", position: "University President" },
  contractorPresident: { key: "contractorPresident", position: "President, contractor (Submitted by)" },
} satisfies Record<string, SignatoryRole>;

const R = SIGNATORY_ROLES;

/** Which signatories each form has (in the printed order). */
export const FORM_SIGNATORIES: Record<string, SignatoryRole[]> = {
  "daily-logbook": [R.siteEngineer],
  "weekly-report": [R.siteEngineer, R.piuHead, R.ecoDirector],
  "monthly-report": [R.siteEngineer, R.piuHead, R.ecoDirector, R.vpAdminFinance, R.president],
  swa: [R.siteEngineer, R.piuHead, R.ecoDirector, R.vpAdminFinance, R.president],
  "pert-cpm": [R.contractorPresident, R.piuHead, R.ecoDirector, R.vpAdminFinance, R.president],
};
