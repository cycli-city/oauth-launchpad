import { describe, expect, it } from "vitest";

import { days, effort, minutes, plainQuote, scoreLabel, span, waiting, withoutStop } from "@/lib/format";
import type { Timeline } from "@/lib/schema";

const timeline: Timeline = {
  hands_on: { low: 170, high: 580 },
  wait_min_days: 0,
  wait_max_days: 0,
  open_ended: false,
  unknown_waits: [],
  elapsed_min_days: 1,
  elapsed_max_days: 2,
  resubmit_elapsed_max_days: null,
  basis: "none",
};

describe("durations", () => {
  it("picks a unit a person would use", () => {
    expect(minutes(45)).toBe("45 min");
    expect(minutes(170)).toBe("3 hours");
    expect(minutes(4800)).toBe("13 working days");
    expect(days(4 / 24)).toBe("4 hours");
    expect(days(1)).toBe("1 day");
    expect(days(20)).toBe("20 days");
    expect(days(42)).toBe("6 weeks");
    expect(days(84)).toBe("12 weeks");
    expect(days(90)).toBe("3 months");
  });

  it("shares a unit across a range only when both ends have it", () => {
    expect(effort({ low: 170, high: 580 })).toBe("3–9.5 hours");
    expect(effort({ low: 450, high: 1500 })).toBe("1–4 working days");
    expect(effort({ low: 60, high: 240 })).toBe("60 min – 4 hours");
    expect(span("1 day", "20 days")).toBe("1–20 days");
    expect(span("5 days", "5 days")).toBe("5 days");
  });
});

describe("waiting", () => {
  it("never turns an unpublished wait into a number", () => {
    expect(withoutStop("It can take months.")).toBe("It can take months");
    expect(withoutStop("Review by Acme (stage 2)")).toBe("Review by Acme (stage 2)");

    const wait = waiting({ ...timeline, basis: "unknown", open_ended: true });
    expect(wait.value).toBe("Not published");
  });

  it("says when a known wait is not the whole wait", () => {
    const wait = waiting({
      ...timeline,
      basis: "mixed",
      open_ended: true,
      wait_min_days: 15,
      wait_max_days: 20,
    });
    expect(wait.value).toBe("15–20 days, or more");
  });

  it("does not present developers' reports as the provider's word", () => {
    const wait = waiting({
      ...timeline,
      basis: "first_hand",
      wait_min_days: 15,
      wait_max_days: 20,
    });
    expect(wait.note).toContain("not promised by the provider");
  });
});

it("shows a quote's words without its page's markup", () => {
  const quote = "Has a **verified email**. * See [scopes](/x#y) and `read_only`. | Yes |";
  expect(plainQuote(quote)).toBe("Has a verified email. See scopes and read_only. Yes");
  for (const exact of ["Use tasks:read, not *:history.", "4800 * Number of Impressions - 1"]) {
    expect(plainQuote(exact)).toBe(exact);
  }
});

it("shows an uncertain score as a range", () => {
  expect(scoreLabel({ score_low: 9, score_high: 64 })).toBe("9–64");
  expect(scoreLabel({ score_low: 12, score_high: 12 })).toBe("12");
});
