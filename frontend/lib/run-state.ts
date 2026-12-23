import { z } from "zod";

import type { NodeStatus, RunDetail, RunEvent } from "./schema";
import { claimStatus, nodeStatus } from "./schema";

export interface NodeView {
  key: string;
  label: string;
  status: NodeStatus;
  startedAt: number | null;
  finishedAt: number | null;
  note: string | null;
}
export interface FoundClaim {
  id: string;
  statement: string;
  status: z.infer<typeof claimStatus> | "recorded";
  reason: string | null;
  sourceId: string;
  quote: string;
}
export interface FoundSource {
  id: string;
  url: string;
  title: string;
  tier: number;
  kind: string;
}
export type Entry =
  | { seq: number; node: string | null; kind: "search"; query: string; results: number }
  | { seq: number; node: string | null; kind: "source"; source: FoundSource }
  | { seq: number; node: string | null; kind: "unread"; url: string; reason: string }
  | { seq: number; node: string | null; kind: "claim"; id: string }
  | { seq: number; node: string | null; kind: "refused"; statement: string; reason: string }
  | { seq: number; node: string | null; kind: "gap"; question: string }
  | { seq: number; node: string | null; kind: "probe"; name: string; result: string; ok: boolean }
  | { seq: number; node: string | null; kind: "note"; text: string; bad?: boolean };

export interface RunView {
  seq: number;
  nodes: NodeView[];
  provider: { name: string; domain: string; alternatives: { name: string; domain: string }[] } | null;
  sources: Map<string, FoundSource>;
  claims: Map<string, FoundClaim>;
  refused: number;
  gaps: string[];
  entries: Entry[];
  finished: { status: string; slug: string | null; error: string | null } | null;
}

const text = z.string().catch("");
const payload = {
  provider: z.object({
    name: z.string(),
    domain: z.string(),
    alternatives: z.array(z.object({ name: z.string(), domain: z.string() })).catch([]),
  }),
  search: z.object({ query: text, results: z.array(z.unknown()).catch([]) }),
  source: z.object({ id: z.string(), url: text, title: text, tier: z.number(), kind: text }),
  unread: z.object({ url: text, reason: text }),
  claim: z.object({ id: z.string(), statement: text, source_id: text, quote: text }),
  checked: z.object({ id: z.string(), status: claimStatus, reason: text, statement: text }),
  refused: z.object({ statement: text, reason: text }),
  gap: z.object({ question: text }),
  probe: z.object({ name: text, result: text, ok: z.boolean().catch(true) }),
  revised: z.object({ problems: z.array(z.string()).catch([]) }),
  finished: z.object({
    status: text,
    slug: z.string().nullable().catch(null),
    error: z.string().nullable().catch(null),
  }),
};

const time = (iso: string | null) => (iso ? Date.parse(iso) : null);

export function initialView(run: RunDetail): RunView {
  return {
    seq: 0,
    nodes: run.nodes.map((n) => ({
      key: n.key,
      label: n.label,
      status: n.status,
      startedAt: time(n.started_at),
      finishedAt: time(n.finished_at),
      note: n.error,
    })),
    provider: null,
    sources: new Map(),
    claims: new Map(),
    refused: 0,
    gaps: [],
    entries: [],
    finished: null,
  };
}

/** Which stage a finding belongs to. Two stages run at once, so an event names its own when it can. */
function runningNode(view: RunView): string | null {
  const running = view.nodes.filter((n) => n.status === "running");
  return running.length === 1 ? running[0]!.key : null;
}

/**
 * Folds stored events into what the page shows. Pure, and safe to replay: an event that was
 * already applied is ignored, so a reconnect can't count anything twice.
 */
export function applyEvents(view: RunView, events: RunEvent[]): RunView {
  const fresh = events.filter((e) => e.seq > view.seq).sort((a, b) => a.seq - b.seq);
  if (fresh.length === 0) return view;
  const next: RunView = {
    ...view,
    sources: new Map(view.sources),
    claims: new Map(view.claims),
    gaps: [...view.gaps],
    entries: [...view.entries],
  };
  for (const event of fresh) apply(next, event);
  return next;
}

function setNode(view: RunView, key: string | null, change: Partial<NodeView>) {
  view.nodes = view.nodes.map((n) => (n.key === key ? { ...n, ...change } : n));
}

function apply(view: RunView, event: RunEvent) {
  view.seq = event.seq;
  const at = Date.parse(event.at);
  const { data, type } = event;
  const status = type.startsWith("node.") ? nodeStatus.safeParse(type.slice(5)) : null;
  if (type === "node.started") {
    setNode(view, event.node, { status: "running", startedAt: at, finishedAt: null, note: null });
    return;
  }
  if (type === "node.retrying") {
    setNode(view, event.node, { note: `Trying again: ${text.parse(data.error)}` });
    return;
  }
  if (status?.success) {
    const note = data.error ?? data.summary;
    setNode(view, event.node, {
      status: status.data,
      finishedAt: at,
      note: typeof note === "string" && note ? note : null,
    });
    return;
  }

  const base = { seq: event.seq, node: event.node ?? runningNode(view) };
  const add = (entry: Entry) => view.entries.push(entry);
  switch (type) {
    case "provider.identified": {
      const found = payload.provider.safeParse(data);
      if (!found.success) return;
      view.provider = found.data;
      add({ ...base, kind: "note", text: `This is ${found.data.name}, ${found.data.domain}` });
      return;
    }
    case "search.done": {
      const { query, results } = payload.search.parse(data);
      add({ ...base, kind: "search", query, results: results.length });
      return;
    }
    case "source.found": {
      const found = payload.source.safeParse(data);
      if (!found.success) return;
      view.sources.set(found.data.id, found.data);
      if (found.data.kind !== "probe") add({ ...base, kind: "source", source: found.data });
      return;
    }
    case "source.failed":
      add({ ...base, kind: "unread", ...payload.unread.parse(data) });
      return;
    case "claim.recorded": {
      const found = payload.claim.safeParse(data);
      if (!found.success) return;
      const { id, statement, source_id: sourceId, quote } = found.data;
      view.claims.set(id, { id, statement, sourceId, quote, status: "recorded", reason: null });
      add({ ...base, kind: "claim", id });
      return;
    }
    case "claim.checked": {
      const found = payload.checked.safeParse(data);
      const claim = found.success ? view.claims.get(found.data.id) : undefined;
      if (!found.success || !claim) return;
      view.claims.set(claim.id, { ...claim, status: found.data.status, reason: found.data.reason });
      return;
    }
    case "claim.refused":
      view.refused += 1;
      add({ ...base, kind: "refused", ...payload.refused.parse(data) });
      return;
    case "gap.noted": {
      const { question } = payload.gap.parse(data);
      view.gaps.push(question);
      add({ ...base, kind: "gap", question });
      return;
    }
    case "probe.done":
      add({ ...base, kind: "probe", ...payload.probe.parse(data) });
      return;
    case "guide.revised": {
      const { problems } = payload.revised.parse(data);
      const count = problems.length;
      add({
        ...base,
        kind: "note",
        bad: true,
        text: `The draft was sent back: ${count} statement${count === 1 ? "" : "s"} had no evidence`,
      });
      return;
    }
    case "run.resumed": {
      const kept = new Set(z.array(z.string()).catch([]).parse(data.kept));
      view.nodes = view.nodes.map((n) =>
        kept.has(n.key)
          ? n
          : { ...n, status: "pending", startedAt: null, finishedAt: null, note: null },
      );
      view.finished = null;
      add({ ...base, kind: "note", text: "Picked up again after an interruption" });
      return;
    }
    case "run.finished":
      view.finished = payload.finished.parse(data);
      return;
  }
}
