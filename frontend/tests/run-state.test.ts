import { describe, expect, it } from "vitest";

import { applyEvents, initialView } from "@/lib/run-state";
import type { RunDetail, RunEvent } from "@/lib/schema";

const run: RunDetail = {
  id: "r",
  query: "Acme",
  status: "running",
  error: null,
  usage: {},
  profile: null,
  guide_slug: null,
  cancel_requested: false,
  created_at: "2026-12-01T00:00:00Z",
  started_at: null,
  finished_at: null,
  nodes: ["identify", "docs", "approval"].map((key) => ({
    key,
    label: key,
    status: "pending",
    attempts: 0,
    error: null,
    started_at: null,
    finished_at: null,
  })),
};

let seq = 0;
function event(type: string, data: Record<string, unknown> = {}, node: string | null = null) {
  seq += 1;
  return { seq, type, node, data, at: `2026-12-01T00:00:${String(seq).padStart(2, "0")}Z` };
}

const events: RunEvent[] = [
  event("node.started", {}, "identify"),
  event("provider.identified", { name: "Acme", domain: "acme.com", alternatives: [] }),
  event("node.succeeded", {}, "identify"),
  event("node.started", {}, "docs"),
  event("node.started", {}, "approval"),
  event(
    "source.found",
    { id: "s1", url: "https://acme.com/d", title: "Docs", tier: 1, kind: "documentation" },
    "docs",
  ),
  event(
    "claim.recorded",
    { id: "c1", statement: "Use HTTPS.", source_id: "s1", quote: "Use HTTPS." },
    "docs",
  ),
  event("claim.refused", { statement: "It is free.", reason: "quote not found in s1" }, "approval"),
  event("claim.checked", {
    id: "c1",
    status: "inferred",
    reason: "partial: drops a condition",
    statement: "Use HTTPS.",
  }),
  event("run.finished", { status: "partial", slug: "acme", error: null }),
];

describe("applyEvents", () => {
  it("builds the page from the event log alone", () => {
    const view = applyEvents(initialView(run), events);
    expect(view.provider?.name).toBe("Acme");
    expect(view.nodes.map((n) => n.status)).toEqual(["succeeded", "running", "running"]);
    expect(view.claims.get("c1")?.status).toBe("inferred");
    expect(view.refused).toBe(1);
    expect(view.finished).toEqual({ status: "partial", slug: "acme", error: null });
  });

  it("gives the same result when events are replayed or split up", () => {
    const whole = applyEvents(initialView(run), events);
    let pieces = initialView(run);
    for (const e of events) pieces = applyEvents(pieces, [e]);
    expect(pieces).toEqual(whole);
    expect(applyEvents(whole, events)).toBe(whole);
  });

  it("files a finding under the stage that made it when two run at once", () => {
    const view = applyEvents(initialView(run), events);
    expect(view.entries.filter((e) => e.node === "docs").map((e) => e.kind)).toEqual([
      "source",
      "claim",
    ]);
  });

  it("clears the marks of a stopped attempt when the run is picked up again", () => {
    const stopped = [
      event("node.started", {}, "identify"),
      event("node.succeeded", {}, "identify"),
      event("node.failed", { error: "limit reached" }, "docs"),
      event("node.skipped", { because: "docs" }, "approval"),
      event("run.finished", { status: "failed" }),
      event("run.resumed", { kept: ["identify"] }),
    ];
    const view = applyEvents(initialView(run), stopped);
    expect(view.nodes.map((n) => n.status)).toEqual(["succeeded", "pending", "pending"]);
    expect(view.nodes[1]?.note).toBeNull();
    expect(view.finished).toBeNull();
  });

  it("ignores events it does not understand", () => {
    const odd = [event("something.new"), event("claim.recorded", { nope: true })];
    const view = applyEvents(initialView(run), odd);
    expect(view.entries).toEqual([]);
  });
});
