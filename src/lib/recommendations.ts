// AI construction recommendations for a project (POST /api/v1/projects/{id}/recommendations).
// The backend builds them with Gemini from the project's own data and checks that each one
// cites that data. No framework imports, so the response check is unit-tested.

export type RecommendationFact = { id: string; source: string; label: string; text: string };
export type MissingData = { key: string; label: string; reason: string; integration_needed: string };
export type Recommendation = { title: string; recommendation: string; category: string; priority: "high" | "medium" | "low"; basis: string[] };

export type ProjectRecommendations = {
  status: "ok" | "insufficient-data";
  generated_at: string | null;
  model: string | null;
  reused: boolean;
  recommendations: Recommendation[];
  withheld: number;
  limitations: string[];
  facts: RecommendationFact[];
  missing_data: MissingData[];
  weather_status: string;
  disclaimer: string;
};

/** Who is offered recommendations; the backend checks again (with project access). */
export function canRequestRecommendations(role: string): boolean {
  return role === "admin" || role === "manager" || role === "site_engineer";
}

export function recommendationsUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/recommendations`;
}

const PRIORITIES = new Set(["high", "medium", "low"]);
const strings = (value: unknown) => (Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : []);

/** The backend's answer, or null when it is not what was expected (nothing is filled in). */
export function parseRecommendations(data: unknown): ProjectRecommendations | null {
  const body = data as Partial<ProjectRecommendations> | null;
  if (!body || (body.status !== "ok" && body.status !== "insufficient-data") || !Array.isArray(body.facts) || !Array.isArray(body.missing_data)) return null;
  const facts = body.facts.filter((fact) => typeof fact?.id === "string" && typeof fact.text === "string");
  const known = new Set(facts.map((fact) => fact.id));
  const recommendations = (Array.isArray(body.recommendations) ? body.recommendations : []).filter(
    (item) => typeof item?.title === "string" && typeof item.recommendation === "string" && PRIORITIES.has(item.priority) && strings(item.basis).length > 0 && strings(item.basis).every((id) => known.has(id)),
  );
  return {
    status: body.status,
    generated_at: typeof body.generated_at === "string" ? body.generated_at : null,
    model: typeof body.model === "string" ? body.model : null,
    reused: body.reused === true,
    recommendations,
    withheld: typeof body.withheld === "number" ? body.withheld : 0,
    limitations: strings(body.limitations),
    facts,
    missing_data: body.missing_data.filter((item) => typeof item?.label === "string"),
    weather_status: typeof body.weather_status === "string" ? body.weather_status : "",
    disclaimer: typeof body.disclaimer === "string" ? body.disclaimer : "",
  };
}

export function priorityLabel(priority: string): string {
  return priority === "high" ? "High priority" : priority === "medium" ? "Medium priority" : "Low priority";
}

/** Why there were no recommendations to generate. */
export function insufficientDataMessage(weatherStatus: string): string {
  if (weatherStatus === "no-coordinates") return "Not enough project data to generate recommendations: the project has no map location (so no forecast), and no activity, Daily Log Book, progress or cost data is stored yet.";
  if (weatherStatus === "unavailable") return "Not enough project data to generate recommendations right now: the weather forecast could not be loaded, and no activity, Daily Log Book, progress or cost data is stored yet. Please try again later.";
  return "Not enough project data to generate recommendations yet.";
}
