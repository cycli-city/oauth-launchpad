import Link from "next/link";

import { date } from "@/lib/format";
import type { RunSummary } from "@/lib/schema";

const SAID: Record<RunSummary["status"], string> = {
  queued: "Waiting to start",
  running: "In progress",
  succeeded: "Guide ready",
  partial: "Guide ready, with gaps",
  failed: "No guide",
  cancelled: "Cancelled",
};

export function RecentRuns({ runs }: { runs: RunSummary[] }) {
  if (runs.length === 0) return null;
  return (
    <section aria-labelledby="recent-title" className="page mt-16">
      <h2 id="recent-title" className="text-xl font-semibold">
        Recent research
      </h2>
      <p className="mt-1 text-sm text-ink-2">
        Open a run to see every search, page and claim behind it.
      </p>
      <ul className="mt-4 divide-y divide-line border-y border-line">
        {runs.slice(0, 6).map((run) => (
          <li key={run.id} className="relative flex flex-wrap items-baseline gap-x-4 py-2.5 text-sm">
            <Link href={`/runs/${run.id}`} className="font-medium after:absolute after:inset-0">
              {run.profile?.name ?? run.query}
            </Link>
            <span className="text-ink-2">{SAID[run.status]}</span>
            <time dateTime={run.created_at} className="ml-auto text-ink-3">
              {date(run.created_at)}
            </time>
          </li>
        ))}
      </ul>
    </section>
  );
}
