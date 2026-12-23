"use client";

import { ArrowRight, Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useDeferredValue, useMemo, useRef, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { runAccepted } from "@/lib/schema";
import type { GuideCard, RunSummary } from "@/lib/schema";
import { filterGuides, type Filters, NO_FILTERS } from "@/lib/library";

import { Library } from "./library";
import { NextUp } from "./next-up";
import { RecentRuns } from "./recent-runs";

/** Search, library and "research it" are one flow: typing narrows the list, submitting fills a gap. */
export function Launcher({
  guides,
  runs,
  live,
}: {
  guides: GuideCard[];
  runs: RunSummary[];
  live: { on: boolean; reason: string | null };
}) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const deferred = useDeferredValue(query);
  const shown = useMemo(
    () => filterGuides(guides, deferred, filters),
    [guides, deferred, filters],
  );
  const name = query.trim();
  const matched = useMemo(() => filterGuides(guides, query, NO_FILTERS), [guides, query]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (name.length < 2) {
      setError("Enter an app's name or website.");
      input.current?.focus();
      return;
    }
    setSending(true);
    setError(null);
    try {
      const answer = await api("/api/runs", runAccepted, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: name }),
      });
      router.push(answer.kind === "existing" ? `/guides/${answer.slug}` : `/runs/${answer.run_id}`);
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : "Something went wrong. Try again.");
      setSending(false);
    }
  }

  const example = runs.find((r) => r.status === "succeeded");

  let hint: string | null = null;
  if (name.length >= 2 && matched.length === 0) {
    hint = live.on
      ? `No guide for “${name}” yet. Press Get the guide and agents will research it now. It takes about 5 minutes.`
      : `No guide for “${name}” yet. ${live.reason ?? "Live research is off."}`;
  }

  return (
    <>
      <section className="page pt-16 pb-14 sm:pt-24">
        <h1 className="max-w-3xl text-4xl leading-[1.08] font-semibold sm:text-5xl">
          See what it takes to launch an OAuth app, before you build on it
        </h1>
        <p className="mt-5 max-w-xl text-lg text-ink-2">
          Look up an app to see the setup steps, how long approval takes, what usually goes wrong,
          and what your agent can do for you.
        </p>
        <form onSubmit={submit} noValidate className="mt-9 max-w-2xl">
          <label htmlFor="app" className="text-sm font-medium">
            App name or website
          </label>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <input
              ref={input}
              id="app"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setError(null);
              }}
              maxLength={200}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              enterKeyHint="go"
              aria-describedby="app-hint"
              aria-invalid={error !== null}
              className="h-12 min-w-0 flex-1 rounded-md border border-line-strong bg-panel px-4 text-base placeholder:text-ink-3"
              placeholder="Notion, or notion.com"
            />
            <button type="submit" disabled={sending} className="btn btn-main h-12 px-5 text-base">
              {sending ? (
                <Loader2 className="size-4 animate-spin" aria-hidden />
              ) : (
                <ArrowRight className="size-4" aria-hidden />
              )}
              Get the guide
            </button>
          </div>
          <p
            id="app-hint"
            role="status"
            className={`mt-3 min-h-6 text-sm ${error ? "text-bad" : "text-ink-2"}`}
          >
            {error ?? hint}
          </p>
          {!live.on && example && (
            <p className="text-sm text-ink-2">
              Live research is off on this site, because every run costs money.{" "}
              <Link href={`/runs/${example.id}`} className="link">
                Step through a real run on {example.profile?.name ?? example.query}
              </Link>{" "}
              to see how a guide is made.
            </p>
          )}
        </form>
      </section>
      <Library
        guides={shown}
        total={guides.length}
        filters={filters}
        onFilters={setFilters}
        searching={name.length > 0}
        onReset={() => {
          setFilters(NO_FILTERS);
          setQuery("");
        }}
      />
      {live.on && (
        <NextUp
          known={guides}
          onPick={(app) => {
            setQuery(app);
            setError(null);
            input.current?.focus();
            input.current?.scrollIntoView({ block: "center", behavior: "smooth" });
          }}
        />
      )}
      <RecentRuns runs={runs} />
    </>
  );
}
