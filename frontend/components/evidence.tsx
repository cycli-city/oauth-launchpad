"use client";

import * as Popover from "@radix-ui/react-popover";
import { ExternalLink } from "lucide-react";
import { createContext, type ReactNode, useContext, useMemo } from "react";

import { host, plainQuote, STATUS } from "@/lib/format";
import type { Claim, ClaimStatus, Source } from "@/lib/schema";

interface Evidence {
  claims: Map<string, Claim>;
  sources: Map<string, Source>;
}
const EvidenceContext = createContext<Evidence>({ claims: new Map(), sources: new Map() });

export function EvidenceProvider({
  claims,
  sources,
  children,
}: {
  claims: Claim[];
  sources: Source[];
  children: ReactNode;
}) {
  const value = useMemo(
    () => ({
      claims: new Map(claims.map((c) => [c.id, c])),
      sources: new Map(sources.map((s) => [s.id, s])),
    }),
    [claims, sources],
  );
  return <EvidenceContext value={value}>{children}</EvidenceContext>;
}

const TONE: Record<ClaimStatus, string> = {
  verified: "bg-ok",
  observed: "bg-seen",
  reported: "bg-soft",
  inferred: "bg-soft",
  disputed: "bg-bad",
  unverified: "bg-ink-3",
  rejected: "bg-bad",
};
/** Weakest first: a statement is only as good as the shakiest thing it leans on. */
const WEAKEST: ClaimStatus[] = [
  "rejected",
  "disputed",
  "unverified",
  "reported",
  "inferred",
  "observed",
  "verified",
];

export function StatusDot({ status }: { status: ClaimStatus }) {
  return <span className={`inline-block size-2 shrink-0 rounded-full ${TONE[status]}`} aria-hidden />;
}

export function StatusLabel({ status }: { status: ClaimStatus }) {
  return (
    <span className="inline-flex items-center gap-1.5" title={STATUS[status].meaning}>
      <StatusDot status={status} />
      {STATUS[status].label}
    </span>
  );
}

const SOURCE_KIND: Record<string, string> = {
  documentation: "official documentation",
  support: "official support",
  policy: "official policy",
  portal: "official portal",
  blog: "official blog",
  repository: "official repository",
  third_party: "third party",
  community: "community",
  probe: "our own check",
  first_hand: "first-hand account",
};

export function SourceLine({ source }: { source: Source }) {
  const kind = SOURCE_KIND[source.kind] ?? source.kind;
  const linked = source.url.startsWith("https://");
  return (
    <span className="text-sm text-ink-3">
      {linked ? (
        <a href={source.url} target="_blank" rel="noreferrer" className="link text-ink-2">
          {source.title}
          <ExternalLink className="ml-1 inline size-3" aria-label="(opens in a new tab)" />
        </a>
      ) : (
        <span className="text-ink-2">{source.title}</span>
      )}{" "}
      {linked ? `${host(source.url)}, ` : ""}
      {kind}
    </span>
  );
}

export function Quotes({ claim, sources }: { claim: Claim; sources: Map<string, Source> }) {
  return claim.citations.map((citation, index) => {
    const source = sources.get(citation.source_id);
    return (
      <div key={index} className="mt-2">
        <blockquote className="border-l-2 border-line-strong pl-3 text-sm break-words text-ink-2">
          {plainQuote(citation.quote)}
        </blockquote>
        {source && (
          <p className="mt-1 pl-3">
            <SourceLine source={source} />
          </p>
        )}
      </div>
    );
  });
}

/** The mark after a statement that opens what backs it. */
export function Cite({ ids }: { ids: string[] }) {
  const { claims, sources } = useContext(EvidenceContext);
  const found = ids.map((id) => claims.get(id)).filter((c) => c !== undefined);
  if (found.length === 0) return null;
  const weakest = WEAKEST.find((s) => found.some((c) => c.status === s)) ?? "unverified";
  const count = found.length;
  return (
    <Popover.Root>
      <Popover.Trigger
        className="mx-1 inline-flex h-5 items-center gap-1 rounded border border-line bg-panel px-1.5 align-[0.05em] text-xs text-ink-2 tabular-nums transition-colors hover:border-line-strong hover:text-ink data-[state=open]:border-ink"
        aria-label={`Show evidence: ${count} ${count === 1 ? "claim" : "claims"}, ${STATUS[weakest].label.toLowerCase()}`}
      >
        <StatusDot status={weakest} />
        {count}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          sideOffset={6}
          collisionPadding={16}
          className="arrive z-40 max-h-[min(28rem,var(--radix-popover-content-available-height))] w-[min(26rem,calc(100vw-2rem))] overflow-y-auto rounded-lg border border-line-strong bg-panel p-4 shadow-lg"
        >
          <ul className="space-y-4 divide-y divide-line [&>li+li]:pt-4">
            {found.map((claim) => (
              <li key={claim.id}>
                <p className="text-sm">
                  <StatusLabel status={claim.status} />
                </p>
                <p className="mt-1 text-sm">{claim.statement}</p>
                <Quotes claim={claim} sources={sources} />
              </li>
            ))}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
