"use client";

import { useMemo, useState } from "react";

import { STATUS, words } from "@/lib/format";
import type { Claim, ClaimStatus, Source } from "@/lib/schema";

import { Quotes, StatusDot } from "./evidence";

const ORDER = Object.keys(STATUS) as ClaimStatus[];
const PAGE = 12;

export function EvidenceList({ claims, sources }: { claims: Claim[]; sources: Source[] }) {
  const byId = useMemo(() => new Map(sources.map((s) => [s.id, s])), [sources]);
  const [status, setStatus] = useState<ClaimStatus | "all">("all");
  const [all, setAll] = useState(false);
  const counts = useMemo(() => {
    const result = new Map<ClaimStatus, number>();
    for (const claim of claims) result.set(claim.status, (result.get(claim.status) ?? 0) + 1);
    return result;
  }, [claims]);
  const matching = claims.filter((c) => status === "all" || c.status === status);
  const shown = all ? matching : matching.slice(0, PAGE);

  return (
    <div>
      <div role="group" aria-label="Show claims by status" className="flex flex-wrap gap-2">
        <Filter active={status === "all"} onPress={() => setStatus("all")}>
          All <span className="text-ink-3 tabular-nums">{claims.length}</span>
        </Filter>
        {ORDER.filter((s) => counts.has(s)).map((s) => (
          <Filter key={s} active={status === s} onPress={() => setStatus(s)}>
            <StatusDot status={s} />
            {STATUS[s].label} <span className="text-ink-3 tabular-nums">{counts.get(s)}</span>
          </Filter>
        ))}
      </div>
      {status !== "all" && <p className="mt-3 text-sm text-ink-2">{STATUS[status].meaning}.</p>}
      <ul className="mt-4 divide-y divide-line border-y border-line">
        {shown.map((claim) => (
          <li key={claim.id} id={claim.id}>
            <details className="group py-3">
              <summary className="flex items-start gap-3">
                <span className="mt-2">
                  <StatusDot status={claim.status} />
                </span>
                <span className="min-w-0 flex-1 break-words">
                  <span className="sr-only">{STATUS[claim.status].label}: </span>
                  {claim.statement}
                </span>
              </summary>
              <div className="mt-2 ml-5 max-w-3xl">
                <p className="text-sm text-ink-3">
                  {STATUS[claim.status].label}, {claim.confidence} confidence.{" "}
                  {words(claim.topic)}, {claim.modality}
                  {claim.applies_to ? `, for ${claim.applies_to}` : ""}.
                </p>
                <Quotes claim={claim} sources={byId} />
                {claim.checks.length > 0 && (
                  <ul className="mt-3 space-y-1 text-sm text-ink-2">
                    {claim.checks.map((check, index) => (
                      <li key={index}>
                        <span className={check.passed ? "text-ok" : "text-soft"}>
                          {check.passed ? "Passed" : "Flagged"}
                        </span>{" "}
                        {words(check.gate)}: {check.detail}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </details>
          </li>
        ))}
      </ul>
      {matching.length > shown.length && (
        <button type="button" className="btn mt-4" onClick={() => setAll(true)}>
          Show all {matching.length}
        </button>
      )}
    </div>
  );
}

function Filter({
  active,
  onPress,
  children,
}: {
  active: boolean;
  onPress: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onPress}
      className={`inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm transition-colors ${
        active ? "border-ink bg-panel" : "border-line text-ink-2 hover:border-line-strong"
      }`}
    >
      {children}
    </button>
  );
}
