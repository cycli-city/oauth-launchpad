import { describe, expect, it } from "vitest";

import { filterGuides, NO_FILTERS } from "@/lib/library";
import type { Band, GuideCard } from "@/lib/schema";

function card(
  name: string,
  bands: [Band, Band],
  score: [number, number],
  extra: Partial<GuideCard> = {},
): GuideCard {
  return {
    slug: name.toLowerCase(),
    origin: "curated",
    name,
    domain: `${name.toLowerCase()}.com`,
    category: "productivity",
    summary: "",
    aliases: [],
    oauth_support: "yes",
    verdict: "",
    path_name: "",
    paths: 1,
    review: "none",
    assessment: {
      score_low: score[0],
      score_high: score[1],
      band_low: bands[0],
      band_high: bands[1],
      confidence: "high",
      confidence_reason: "",
    },
    timeline: {
      hands_on: { low: 1, high: 2 },
      wait_min_days: 0,
      wait_max_days: 0,
      open_ended: false,
      unknown_waits: [],
      elapsed_min_days: 1,
      elapsed_max_days: score[1],
      resubmit_elapsed_max_days: null,
      basis: "none",
    },
    verification: {},
    generated_at: "2026-12-01T00:00:00Z",
    complete: true,
    ...extra,
  };
}

const guides = [
  card("Gmail", ["very_demanding", "very_demanding"], [80, 85], {
    review: "full",
    aliases: ["google"],
  }),
  card("Linear", ["straightforward", "demanding"], [9, 64], { review: null }),
  card("GitHub", ["straightforward", "straightforward"], [5, 5], { category: "developer_tools" }),
];
const names = (list: GuideCard[]) => list.map((g) => g.name);

describe("filterGuides", () => {
  it("finds an app by name, alias, domain or a pasted address", () => {
    for (const query of ["git", "GitHub.com", "https://www.github.com/settings/apps"]) {
      expect(names(filterGuides(guides, query, NO_FILTERS))).toEqual(["GitHub"]);
    }
    expect(names(filterGuides(guides, "google", NO_FILTERS))).toEqual(["Gmail"]);
  });

  it("lists an uncertain guide under every band it might belong to", () => {
    for (const difficulty of ["straightforward", "moderate", "demanding"] as const) {
      expect(names(filterGuides(guides, "", { ...NO_FILTERS, difficulty }))).toContain("Linear");
    }
  });

  it("does not count an unknown review as either answer", () => {
    expect(names(filterGuides(guides, "", { ...NO_FILTERS, review: "none" }))).toEqual(["GitHub"]);
    expect(names(filterGuides(guides, "", { ...NO_FILTERS, review: "needed" }))).toEqual(["Gmail"]);
  });

  it("puts waits nobody has published last when sorting by speed", () => {
    const open = card("Open", ["moderate", "moderate"], [1, 1]);
    open.timeline = { ...open.timeline, open_ended: true };
    const sorted = filterGuides([open, ...guides], "", { ...NO_FILTERS, sort: "fastest" });
    expect(names(sorted).at(-1)).toBe("Open");
  });
});
