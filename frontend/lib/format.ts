import type { Actor, Assessment, Band, ClaimStatus, Timeline, Wait } from "./schema";

const WORKDAY_MINUTES = 6 * 60;
/** From here on, days say more than hours. */
const LONG = 16 * 60;

function plural(value: number, unit: string): string {
  return `${value} ${unit}${value === 1 ? "" : "s"}`;
}

/** A single span of hands-on work. */
export function minutes(value: number): string {
  if (value < 90) return `${value} min`;
  if (value < LONG) return plural(Math.round(value / 30) / 2, "hour");
  return `${Math.round(value / WORKDAY_MINUTES)} working days`;
}

/** Joins two ends and drops a unit they share: "2–5 hours", "45 min–2 hours". */
export function span(low: string, high: string): string {
  if (low === high) return low;
  const [lowNumber, ...lowUnit] = low.split(" ");
  const [, ...highUnit] = high.split(" ");
  const same = (unit: string[]) => unit.join(" ").replace(/s$/, "");
  return same(lowUnit) === same(highUnit) ? `${lowNumber}–${high}` : `${low} – ${high}`;
}

export function effort(range: { low: number; high: number }): string {
  // Once the upper end is counted in days, so is the lower one: "1–4", not "7 hours – 4 days".
  if (range.high >= LONG && range.low < LONG && range.low >= WORKDAY_MINUTES / 2) {
    return span(plural(Math.round(range.low / WORKDAY_MINUTES), "working day"), minutes(range.high));
  }
  return span(minutes(range.low), minutes(range.high));
}

export function days(value: number): string {
  if (value * 24 < 1) return `${Math.max(1, Math.round(value * 1440))} min`;
  if (value < 1) return plural(Math.round(value * 24), "hour");
  if (value < 28) return plural(Math.round(value), "day");
  if (value < 90) return plural(Math.round(value / 7), "week");
  return plural(Math.round(value / 30), "month");
}

/** "Up to 10 days" has no lower end, and showing one would invent it. */
export function daysSpan(low: number, high: number): string {
  return low === 0 ? `Up to ${days(high)}` : span(days(low), days(high));
}

/** For a wait's name, which gets its own punctuation after it. Some are written as sentences. */
export function withoutStop(text: string): string {
  return text.replace(/[\s.;,]+$/, "");
}

export function waitSpan(wait: Pick<Wait, "min_days" | "max_days">): string | null {
  if (wait.min_days === null || wait.max_days === null) return null;
  return daysSpan(wait.min_days, wait.max_days);
}

/** The waiting line of a path, honest about what nobody has published. */
export function waiting(timeline: Timeline): { value: string; note: string } {
  if (timeline.basis === "none") return { value: "None", note: "Nothing here waits on the provider" };
  if (timeline.basis === "unknown") {
    return { value: "Not published", note: "The provider gives no time" };
  }
  const value = daysSpan(timeline.wait_min_days, timeline.wait_max_days);
  const basis = {
    documented: "Stated by the provider",
    first_hand: "Reported by developers, not promised by the provider",
    mixed: "Part published, part reported",
  }[timeline.basis];
  return timeline.open_ended
    ? { value: `${value}, or more`, note: `${basis}; another wait has no published time` }
    : { value, note: basis };
}

export const BANDS: Record<Band, string> = {
  straightforward: "Straightforward",
  moderate: "Moderate",
  demanding: "Demanding",
  very_demanding: "Very demanding",
};

export function bandLabel(a: Pick<Assessment, "band_low" | "band_high">): string {
  if (a.band_low === a.band_high) return BANDS[a.band_low];
  return `${BANDS[a.band_low]} to ${BANDS[a.band_high].toLowerCase()}`;
}

export function scoreLabel(a: Pick<Assessment, "score_low" | "score_high">): string {
  return a.score_low === a.score_high ? `${a.score_low}` : `${a.score_low}–${a.score_high}`;
}

export const ACTORS: Record<Actor, string> = {
  agent: "Agent can do this",
  together: "Agent prepares, you finish",
  you: "Only you can do this",
};

export const STATUS: Record<ClaimStatus, { label: string; meaning: string }> = {
  verified: {
    label: "Verified",
    meaning: "Quoted from an official source, and a second reading agreed",
  },
  observed: { label: "Observed", meaning: "Seen by calling the provider" },
  reported: { label: "Reported", meaning: "No official source says this" },
  inferred: { label: "Inferred", meaning: "The source points this way without saying it outright" },
  disputed: { label: "Disputed", meaning: "Sources disagree" },
  unverified: { label: "Unverified", meaning: "Recorded, but not checked" },
  rejected: { label: "Rejected", meaning: "Failed a check; not used in the guide" },
};

export function words(value: string): string {
  const text = value.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const CATEGORY_NAMES: Record<string, string> = {
  crm_sales: "CRM and sales",
  marketing_social: "Marketing and social",
  data_storage: "Data and storage",
  design_media: "Design and media",
  hr: "HR",
};
export function category(value: string): string {
  return CATEGORY_NAMES[value] ?? words(value);
}

export function date(iso: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(iso));
}

export function clock(milliseconds: number): string {
  const total = Math.max(0, Math.floor(milliseconds / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** A quote without its page's Markdown. The words are untouched; only the markup goes. */
export function plainQuote(quote: string): string {
  return quote
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\*\*|__|`/g, "")
    // A bullet follows the end of a sentence. Anywhere else, "4800 * n" is a formula.
    .replace(/(^|[.:;!?]\s+)(?:[*-]|#{1,6}|>)\s+(?=\S)/g, "$1")
    .replace(/\s*\|\s*/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}
