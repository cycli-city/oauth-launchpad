"use client";

import { useMutation } from "@tanstack/react-query";
import {
  ArrowRight,
  Ban,
  Check,
  CircleDashed,
  FileText,
  FileX,
  FlaskConical,
  HelpCircle,
  Loader2,
  type LucideIcon,
  MinusCircle,
  Quote,
  Search,
  StickyNote,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { z } from "zod";

import { api, ApiError } from "@/lib/api";
import { clock, host, plainQuote, STATUS } from "@/lib/format";
import type { Entry, NodeView, RunView as View } from "@/lib/run-state";
import type { NodeStatus, RunDetail } from "@/lib/schema";
import { useRun } from "@/lib/use-run";

import { StatusDot } from "./evidence";

const resumed = z.object({ id: z.string() });

const TITLES: Record<RunDetail["status"], string> = {
  queued: "Waiting to start",
  running: "Researching",
  succeeded: "Guide ready",
  partial: "Guide ready, with gaps",
  failed: "No guide this time",
  cancelled: "Research cancelled",
};

function useNow(active: boolean): number | null {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    if (!active) return;
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, 1000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [active]);
  return now;
}

export function RunView({ initial }: { initial: RunDetail }) {
  const { run, view, connected, active } = useRun(initial);
  const now = useNow(active);
  const [stage, setStage] = useState<string | null>(null);
  const name = view.provider?.name ?? run.profile?.name ?? run.query;
  const started = run.started_at ? Date.parse(run.started_at) : null;
  const end = run.finished_at ? Date.parse(run.finished_at) : now;
  const cancel = useMutation({
    mutationFn: () => api(`/api/runs/${run.id}/cancel`, resumed, { method: "POST" }),
  });
  const others = view.provider?.alternatives ?? [];

  return (
    <div className="page pt-10">
      <header className="flex flex-wrap items-start justify-between gap-6">
        <div>
          <p className="text-sm text-ink-3" role="status">
            {TITLES[run.status]}
            {started && end ? <span className="tabular-nums"> · {clock(end - started)}</span> : null}
          </p>
          <h1 className="mt-1 text-3xl font-semibold break-words sm:text-4xl">{name}</h1>
          {others.length > 0 && active && (
            <p className="mt-2 max-w-2xl text-sm text-ink-2">
              Looking at {view.provider?.domain}. If you meant{" "}
              {others.map((o) => `${o.name} (${o.domain})`).join(" or ")}, cancel and enter that
              website instead.
            </p>
          )}
        </div>
        {active && (
          <button
            type="button"
            className="btn"
            disabled={cancel.isPending || run.cancel_requested}
            onClick={() => cancel.mutate()}
          >
            {cancel.isPending || run.cancel_requested ? "Cancelling" : "Cancel"}
          </button>
        )}
      </header>

      {cancel.error && (
        <p role="alert" className="mt-4 text-sm text-bad">
          {cancel.error instanceof ApiError ? cancel.error.message : "Couldn't cancel. Try again."}
        </p>
      )}
      {!connected && active && (
        <p role="status" className="mt-4 rounded-md bg-wait-soft px-4 py-3 text-sm">
          The live connection dropped. Reconnecting; nothing is lost.
        </p>
      )}
      <Outcome run={run} name={name} />

      <div className="mt-8 grid gap-8 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside className="lg:sticky lg:top-6 lg:self-start">
          <Stages nodes={view.nodes} now={now} selected={stage} onSelect={setStage} />
          <Tally view={view} />
        </aside>
        <Feed view={view} stage={stage} onClear={() => setStage(null)} active={active} />
      </div>
    </div>
  );
}

function Outcome({ run, name }: { run: RunDetail; name: string }) {
  const resume = useMutation({
    mutationFn: () => api(`/api/runs/${run.id}/resume`, resumed, { method: "POST" }),
    // The event stream of a stopped run is closed, so start the page over.
    onSuccess: () => window.location.reload(),
  });
  if (run.guide_slug) {
    return (
      <div className="panel mt-6 flex flex-wrap items-center justify-between gap-4 border-ink p-5">
        <p>
          {run.status === "partial"
            ? `Part of the research failed, so the ${name} guide marks some answers as unknown.`
            : `The ${name} guide is ready, with its own link to share.`}
        </p>
        <Link href={`/guides/${run.guide_slug}`} className="btn btn-main">
          Open the guide
          <ArrowRight className="size-4" aria-hidden />
        </Link>
      </div>
    );
  }
  if (run.status !== "failed" && run.status !== "cancelled") return null;
  return (
    <div className="panel mt-6 p-5">
      <p className="font-medium">
        {run.status === "failed"
          ? `Why it stopped: ${run.error ?? "an unexpected error"}.`
          : "You stopped this run. What it found so far is below."}
      </p>
      <p className="mt-1 text-ink-2">
        {run.status === "failed"
          ? "Nothing was published. Finished stages are kept, so continuing does not start over. If the app was not recognised, enter its website instead of its name."
          : "No guide was published."}
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          className="btn btn-main"
          disabled={resume.isPending || resume.isSuccess}
          onClick={() => resume.mutate()}
        >
          {resume.isPending || resume.isSuccess ? "Continuing" : "Continue from where it stopped"}
        </button>
        <Link href="/" className="btn">
          Look up another app
        </Link>
      </div>
      {resume.error && (
        <p role="alert" className="mt-3 text-sm text-bad">
          {resume.error instanceof ApiError ? resume.error.message : "Couldn't continue. Try again."}
        </p>
      )}
    </div>
  );
}

const NODE_ICON: Record<NodeStatus, LucideIcon> = {
  pending: CircleDashed,
  running: Loader2,
  succeeded: Check,
  failed: X,
  skipped: MinusCircle,
  cancelled: Ban,
};
const NODE_SAID: Record<NodeStatus, string> = {
  pending: "not started",
  running: "in progress",
  succeeded: "done",
  failed: "failed",
  skipped: "skipped",
  cancelled: "cancelled",
};

function Stages({
  nodes,
  now,
  selected,
  onSelect,
}: {
  nodes: NodeView[];
  now: number | null;
  selected: string | null;
  onSelect: (key: string | null) => void;
}) {
  return (
    <ol aria-label="Research stages" className="-mx-2">
      {nodes.map((node) => {
        const Icon = NODE_ICON[node.status];
        const end = node.finishedAt ?? (node.status === "running" ? now : null);
        return (
          <li key={node.key}>
            <button
              type="button"
              aria-pressed={selected === node.key}
              disabled={node.status === "pending"}
              onClick={() => onSelect(selected === node.key ? null : node.key)}
              className="grid w-full grid-cols-[1rem_1fr_auto] items-baseline gap-x-3 rounded-md px-2 py-2 text-left text-sm transition-colors enabled:hover:bg-sunk disabled:text-ink-3 aria-pressed:bg-sunk"
            >
              <Icon
                className={`size-4 translate-y-0.5 ${
                  node.status === "running"
                    ? "animate-spin"
                    : node.status === "failed"
                      ? "text-bad"
                      : node.status === "succeeded"
                        ? "text-ok"
                        : ""
                }`}
                aria-hidden
              />
              <span className={node.status === "running" ? "font-medium" : ""}>
                {node.label}
                <span className="sr-only">, {NODE_SAID[node.status]}</span>
              </span>
              <span className="text-ink-3 tabular-nums">
                {node.startedAt && end ? clock(end - node.startedAt) : ""}
              </span>
              {node.note && node.status !== "succeeded" && (
                <span className="col-start-2 col-end-4 text-ink-2">{node.note}</span>
              )}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function Tally({ view }: { view: View }) {
  const pages = [...view.sources.values()].filter((s) => s.kind !== "probe");
  const claims = [...view.claims.values()];
  const checked = claims.filter((c) => c.status !== "recorded");
  const rows: [string, number][] = [
    ["Pages read", pages.length],
    ["From the provider", pages.filter((s) => s.tier <= 2).length],
    ["Claims recorded", claims.length],
    ["Refused, no matching quote", view.refused],
    ["Confirmed", claims.filter((c) => c.status === "verified" || c.status === "observed").length],
    ["Weakened or rejected", checked.filter((c) => c.status !== "verified" && c.status !== "observed").length],
    ["Not established", view.gaps.length],
  ];
  return (
    <dl className="mt-4 border-t border-line pt-4 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 py-1">
          <dt className="text-ink-2">{label}</dt>
          <dd className="tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const ICONS: Record<Entry["kind"], LucideIcon> = {
  search: Search,
  source: FileText,
  unread: FileX,
  claim: Quote,
  refused: Ban,
  gap: HelpCircle,
  probe: FlaskConical,
  note: StickyNote,
};

function Feed({
  view,
  stage,
  onClear,
  active,
}: {
  view: View;
  stage: string | null;
  onClear: () => void;
  active: boolean;
}) {
  const [oldestFirst, setOldestFirst] = useState(false);
  const labels = useMemo(() => new Map(view.nodes.map((n) => [n.key, n.label])), [view.nodes]);
  const entries = view.entries.filter((e) => stage === null || e.node === stage);
  const ordered = oldestFirst ? entries : [...entries].reverse();
  const top = useRef<HTMLUListElement>(null);
  return (
    <section aria-labelledby="feed-title" className="min-w-0">
      <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-line pb-3">
        <h2 id="feed-title" className="font-semibold">
          {stage ? labels.get(stage) : "What the agents found"}
        </h2>
        <div className="flex gap-4 text-sm">
          {stage && (
            <button type="button" onClick={onClear} className="link">
              Show every stage
            </button>
          )}
          <button type="button" onClick={() => setOldestFirst((v) => !v)} className="link">
            {oldestFirst ? "Newest first" : "Oldest first"}
          </button>
        </div>
      </div>
      {entries.length === 0 ? (
        <p className="py-10 text-ink-2">
          {stage
            ? stage === "verify"
              ? "This stage re-reads each claim against its page. Its verdicts show on the claims themselves."
              : "This stage left no separate findings."
            : active
              ? "Starting. Findings appear here as they are saved."
              : "This run ended before it found anything."}
        </p>
      ) : (
        <ul ref={top} className="divide-y divide-line">
          {ordered.map((entry) => (
            <Row key={entry.seq} entry={entry} view={view} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Row({ entry, view }: { entry: Entry; view: View }) {
  const Icon = ICONS[entry.kind];
  const bad = entry.kind === "refused" || (entry.kind === "note" && entry.bad);
  return (
    <li className="arrive flex gap-3 py-3">
      <Icon className={`mt-1 size-4 shrink-0 ${bad ? "text-bad" : "text-ink-3"}`} aria-hidden />
      <div className="min-w-0 flex-1 break-words">
        <Content entry={entry} view={view} />
      </div>
    </li>
  );
}

function Content({ entry, view }: { entry: Entry; view: View }) {
  switch (entry.kind) {
    case "search":
      return (
        <p className="text-ink-2">
          Searched for “{entry.query}”, {entry.results} {entry.results === 1 ? "result" : "results"}
        </p>
      );
    case "source":
      return (
        <p className="text-ink-2">
          Read{" "}
          <a href={entry.source.url} target="_blank" rel="noreferrer" className="link text-ink">
            {entry.source.title}
          </a>{" "}
          <span className="text-ink-3">
            {host(entry.source.url)}, {entry.source.tier <= 2 ? "official" : "not official"}
          </span>
        </p>
      );
    case "unread":
      return (
        <p className="text-ink-2">
          Could not read <span className="break-all">{entry.url}</span>: {entry.reason}
        </p>
      );
    case "claim": {
      const claim = view.claims.get(entry.id);
      if (!claim) return null;
      const source = view.sources.get(claim.sourceId);
      const settled = claim.status !== "recorded" ? claim.status : null;
      return (
        <details>
          <summary>
            {claim.statement}
            {settled && (
              <span className="ml-2 inline-flex items-center gap-1.5 text-sm text-ink-2">
                <StatusDot status={settled} />
                {STATUS[settled].label}
              </span>
            )}
          </summary>
          <blockquote className="mt-2 border-l-2 border-line-strong pl-3 text-sm text-ink-2">
            {plainQuote(claim.quote)}
          </blockquote>
          {source && (
            <p className="mt-1 pl-3 text-sm text-ink-3">
              <a href={source.url} target="_blank" rel="noreferrer" className="link">
                {source.title}
              </a>
            </p>
          )}
          {claim.reason && (
            <p className="mt-2 text-sm text-ink-2">Second reading: {claim.reason.replace(/^supported: /, "")}</p>
          )}
        </details>
      );
    }
    case "refused":
      return (
        <>
          <p>
            Refused: <span className="text-ink-2">{entry.statement}</span>
          </p>
          <p className="text-sm text-ink-3">{entry.reason}</p>
        </>
      );
    case "gap":
      return (
        <p>
          Not established: <span className="text-ink-2">{entry.question}</span>
        </p>
      );
    case "probe":
      return (
        <p>
          Tried {entry.name.toLowerCase()}: <span className="text-ink-2">{entry.result}</span>
        </p>
      );
    case "note":
      return <p>{entry.text}</p>;
  }
}
