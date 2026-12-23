import type { Band, GuideCard } from "./schema";

export type Sort = "name" | "easiest" | "fastest" | "newest";
export interface Filters {
  difficulty: Band | "any";
  review: "any" | "none" | "needed";
  category: string;
  sort: Sort;
}
export const NO_FILTERS: Filters = {
  difficulty: "any",
  review: "any",
  category: "any",
  sort: "name",
};

const ORDER: Band[] = ["straightforward", "moderate", "demanding", "very_demanding"];

function matches(guide: GuideCard, query: string): boolean {
  const term = query
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, "")
    .replace(/^www\./, "")
    .split("/")[0]!;
  if (!term) return true;
  return [guide.name, guide.domain, guide.slug, ...guide.aliases].some((text) =>
    text.toLowerCase().includes(term),
  );
}

/** An uncertain guide spans several bands, and should turn up under each of them. */
function inBand(guide: GuideCard, band: Band): boolean {
  const at = ORDER.indexOf(band);
  return (
    at >= ORDER.indexOf(guide.assessment.band_low) && at <= ORDER.indexOf(guide.assessment.band_high)
  );
}

const SORTS: Record<Sort, (a: GuideCard, b: GuideCard) => number> = {
  name: (a, b) => a.name.localeCompare(b.name),
  easiest: (a, b) =>
    a.assessment.score_low +
    a.assessment.score_high -
    (b.assessment.score_low + b.assessment.score_high),
  // A wait nobody has published can't be called fast, so those go last.
  fastest: (a, b) =>
    Number(a.timeline.open_ended) - Number(b.timeline.open_ended) ||
    a.timeline.elapsed_max_days - b.timeline.elapsed_max_days,
  newest: (a, b) => b.generated_at.localeCompare(a.generated_at),
};

export function filterGuides(guides: GuideCard[], query: string, filters: Filters): GuideCard[] {
  return guides
    .filter((g) => matches(g, query))
    .filter((g) => filters.difficulty === "any" || inBand(g, filters.difficulty))
    .filter((g) => filters.category === "any" || g.category === filters.category)
    .filter(
      (g) =>
        filters.review === "any" ||
        (filters.review === "none" ? g.review === "none" : g.review !== "none" && g.review !== null),
    )
    .sort((a, b) => SORTS[filters.sort](a, b) || a.name.localeCompare(b.name));
}
