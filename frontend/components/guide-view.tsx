"use client";

import { Download, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type KeyboardEvent, useRef } from "react";

import {
  ACTORS,
  bandLabel,
  category,
  date,
  days,
  effort,
  scoreLabel,
  waiting,
  waitSpan,
  withoutStop,
} from "@/lib/format";
import type { Actor, GuidePath, GuideResponse, Step } from "@/lib/schema";
import { useProgress } from "@/lib/use-progress";

import { CopyButton } from "./copy-button";
import { Cite, EvidenceProvider } from "./evidence";
import { EvidenceList } from "./evidence-list";
import { OAuthReference } from "./oauth-reference";
import { PathStrip, StripLegend } from "./path-strip";
import { Inline, RichText } from "./rich-text";

const SUPPORT = {
  no: "This app does not offer OAuth to outside developers, as far as we could establish.",
  partial: "OAuth here is limited to some plans, products or approved partners.",
  unknown: "We could not confirm that outside developers can register an OAuth app here.",
  yes: null,
};
const STAGE: Record<string, string> = {
  docs: "app setup",
  approval: "approval rules",
  verify: "the independent check",
  probe: "the endpoint checks",
  discover: "published metadata",
};

export function GuideView({ data, pathKey }: { data: GuideResponse; pathKey: string }) {
  const { guide, slug } = data;
  const path = guide.paths.find((p) => p.key === pathKey) ?? guide.paths[0]!;
  const made = guide.provenance;
  const trusted = (made.summary.verified ?? 0) + (made.summary.observed ?? 0);
  const blockers = guide.blockers.filter(
    (b) => b.path_keys.length === 0 || b.path_keys.includes(path.key),
  );
  const support = SUPPORT[guide.provider.oauth_support];

  return (
    <EvidenceProvider claims={guide.claims} sources={guide.sources}>
      <article className="page pt-10">
        <header>
          <nav aria-label="Breadcrumb" className="text-sm text-ink-3">
            <Link href="/#library" className="hover:text-ink">
              Library
            </Link>{" "}
            / {category(guide.provider.category)}
          </nav>
          <h1 className="mt-3 text-3xl font-semibold sm:text-4xl">{guide.provider.name}</h1>
          <p className="mt-3 max-w-3xl text-lg text-ink-2">{guide.verdict}</p>
          <div className="mt-5 flex flex-wrap items-center gap-2">
            <CopyButton text={async () => location.href.split("#")[0]!}>
              Copy link
            </CopyButton>
            <CopyButton
              text={async () => {
                const response = await fetch(`/api/guides/${slug}.md?version=${data.version}`);
                if (!response.ok) throw new Error("could not load the guide");
                return response.text();
              }}
            >
              Copy for your agent
            </CopyButton>
            <a
              className="btn"
              href={`/api/guides/${slug}.md?version=${data.version}`}
              download={`${slug}-oauth.md`}
            >
              <Download className="size-3.5" aria-hidden />
              Markdown
            </a>
          </div>
          <p className="mt-5 text-sm text-ink-3">
            Researched {date(made.generated_at)}
            {made.origin === "curated" ? " by agents, then reviewed and corrected" : " by agents, not reviewed"}.{" "}
            <a href="#evidence" className="link">
              {trusted} of {guide.claims.filter((c) => c.status !== "rejected").length} claims
            </a>{" "}
            verified or observed directly.
            {data.version < data.latest_version && (
              <>
                {" "}
                This is version {data.version}.{" "}
                <Link href={`/guides/${slug}`} className="link">
                  Open the latest
                </Link>
                .
              </>
            )}
            {made.run_id && (
              <>
                {" "}
                <Link href={`/runs/${made.run_id}`} className="link">
                  See how it was researched
                </Link>
                .
              </>
            )}
          </p>
          {!made.complete && (
            <p role="note" className="mt-4 rounded-md bg-wait-soft px-4 py-3 text-sm">
              Part of the research did not finish: {made.missing.map((m) => STAGE[m] ?? m).join(", ")}.
              What is missing is marked as unknown below.
            </p>
          )}
          {support && (
            <p role="note" className="mt-4 rounded-md bg-wait-soft px-4 py-3 text-sm">
              {support}
            </p>
          )}
        </header>

        <PathTabs paths={guide.paths} current={path.key} defaultKey={guide.default_path} slug={slug} />
        <div role="tabpanel" id="path-panel" aria-labelledby={`tab-${path.key}`}>
          <PathSummary path={path} />
          <Steps key={path.key} slug={slug} path={path} />
        </div>

        {blockers.length > 0 && (
          <Section id="stuck" title="If you get stuck">
            <ul className="divide-y divide-line border-y border-line">
              {blockers.map((blocker) => (
                <li key={blocker.title} className="grid gap-x-8 gap-y-2 py-5 md:grid-cols-[18rem_1fr]">
                  <h3 className="font-medium">
                    <Inline text={blocker.title} />
                    <Cite ids={blocker.claim_ids} />
                  </h3>
                  <dl className="space-y-2 text-ink-2">
                    <div>
                      <dt className="inline font-medium text-ink">You see: </dt>
                      <dd className="inline">
                        <Inline text={blocker.symptom} />
                      </dd>
                    </div>
                    <div>
                      <dt className="inline font-medium text-ink">Do this: </dt>
                      <dd className="inline">
                        <Inline text={blocker.fix} />
                      </dd>
                    </div>
                  </dl>
                </li>
              ))}
            </ul>
          </Section>
        )}

        <Section id="reference" title="OAuth reference">
          <OAuthReference guide={guide} />
        </Section>

        {guide.open_questions.length > 0 && (
          <Section
            id="unknown"
            title="What we could not establish"
            note="Settle these before you commit to a date."
          >
            <ul className="space-y-5">
              {guide.open_questions.map((q) => (
                <li key={q.question} className="max-w-3xl border-l-2 border-wait pl-4">
                  <h3 className="font-medium">{q.question}</h3>
                  <p className="mt-1 text-ink-2">
                    <Inline text={q.why_it_matters} />
                  </p>
                  <p className="mt-1 text-ink-2">
                    <span className="font-medium text-ink">To settle it: </span>
                    <Inline text={q.how_to_resolve} />
                  </p>
                </li>
              ))}
            </ul>
          </Section>
        )}

        {guide.observations.length > 0 && (
          <Section
            id="tried"
            title="What we tried"
            note="Real requests, made without an account and with an app id that does not exist."
          >
            <ul className="divide-y divide-line border-y border-line">
              {guide.observations.map((o, index) => (
                <li key={index} className="grid gap-x-8 gap-y-1 py-4 md:grid-cols-[18rem_1fr]">
                  <h3 className="font-medium">{o.name}</h3>
                  <div>
                    <p className="font-mono text-[0.8125rem] break-all text-ink-2">{o.request}</p>
                    <p className="mt-1">
                      <span className="font-medium">{o.result}.</span>{" "}
                      <span className="text-ink-2">{o.meaning}</span>
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </Section>
        )}

        <Section id="evidence" title="Evidence" note="Every claim in this guide and where it came from.">
          {made.notes.length > 0 && (
            <details className="mb-5 max-w-3xl text-sm">
              <summary className="font-medium">
                {made.origin === "curated"
                  ? `What the review corrected (${made.notes.length})`
                  : "Notes on this version"}
              </summary>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-ink-2">
                {made.notes.map((n) => (
                  <li key={n}>{n.replace(/^Corrected in review: /, "")}</li>
                ))}
              </ul>
            </details>
          )}
          <EvidenceList claims={guide.claims} sources={guide.sources} />
        </Section>
      </article>
    </EvidenceProvider>
  );
}

function Section({
  id,
  title,
  note,
  children,
}: {
  id: string;
  title: string;
  note?: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="mt-16">
      <h2 id={`${id}-title`} className="text-xl font-semibold">
        {title}
      </h2>
      {note && <p className="mt-1 text-ink-2">{note}</p>}
      <div className="mt-5">{children}</div>
    </section>
  );
}

function PathTabs({
  paths,
  current,
  defaultKey,
  slug,
}: {
  paths: GuidePath[];
  current: string;
  defaultKey: string;
  slug: string;
}) {
  const router = useRouter();
  const tabs = useRef(new Map<string, HTMLAnchorElement>());
  if (paths.length === 1) return null;
  const href = (key: string) => `/guides/${slug}${key === defaultKey ? "" : `?path=${key}`}`;

  function onKeyDown(event: KeyboardEvent) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const at = paths.findIndex((p) => p.key === current);
    const next = paths[(at + step + paths.length) % paths.length]!;
    tabs.current.get(next.key)?.focus();
    router.replace(href(next.key), { scroll: false });
  }

  return (
    <section aria-labelledby="paths-title" className="mt-12">
      <h2 id="paths-title" className="font-semibold">
        Which of these are you building?
      </h2>
      <div
        role="tablist"
        aria-labelledby="paths-title"
        onKeyDown={onKeyDown}
        className="mt-3 grid gap-3 md:auto-cols-fr md:grid-flow-col"
      >
        {paths.map((path) => {
          const active = path.key === current;
          return (
            <Link
              key={path.key}
              ref={(node) => {
                if (node) tabs.current.set(path.key, node);
                else tabs.current.delete(path.key);
              }}
              id={`tab-${path.key}`}
              role="tab"
              aria-selected={active}
              aria-controls="path-panel"
              tabIndex={active ? 0 : -1}
              href={href(path.key)}
              scroll={false}
              replace
              className={`flex flex-col rounded-lg border bg-panel p-4 transition-colors ${
                active ? "border-ink ring-1 ring-ink" : "border-line hover:border-line-strong"
              }`}
            >
              <span className="font-medium">{path.name}</span>
              <span className="mt-1 mb-3 text-sm text-ink-2">{path.choose_when}</span>
              <span className="mt-auto text-sm text-ink-3">{bandLabel(path.assessment)}</span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}

function PathSummary({ path }: { path: GuidePath }) {
  const { timeline, assessment } = path;
  const wait = waiting(timeline);
  const again = timeline.resubmit_elapsed_max_days;
  return (
    <section aria-label={`What ${path.name} takes`} className="panel mt-6 p-5 sm:p-6">
      <PathStrip timeline={timeline} large />
      <div className="mt-3">
        <StripLegend timeline={timeline} />
      </div>
      <dl className="mt-6 grid gap-x-8 gap-y-5 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Difficulty" note={`${bandLabel(assessment)}, ${assessment.confidence} confidence`}>
          {scoreLabel(assessment)}
          <span className="text-base font-normal text-ink-3"> / 100</span>
        </Stat>
        <Stat label="Your work" note="Our estimate, for someone who has built OAuth before">
          {effort(timeline.hands_on)}
        </Stat>
        <Stat label="Waiting" note={wait.note}>
          {wait.value}
        </Stat>
        <Stat
          label="If a review is sent back once"
          note={again === null ? "No review time to repeat" : "Work, waiting and one more review"}
        >
          {again === null ? "Not applicable" : `Up to ${days(again)}`}
        </Stat>
      </dl>
      <p className="mt-6 text-ink-2">
        <span className="font-medium text-ink">You end up with: </span>
        <Inline text={path.outcome} />
      </p>
      <details className="mt-5 border-t border-line pt-4">
        <summary className="font-medium">Why this score</summary>
        <p className="mt-2 text-sm text-ink-2">
          {assessment.confidence_reason} The score is added up by fixed rules, listed under{" "}
          <Link href="/how-it-works#score" className="link">
            How it works
          </Link>
          .
        </p>
        <ul className="mt-3 divide-y divide-line">
          {path.assessment.dimensions.map((d) => (
            <li
              key={d.key}
              className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-0.5 py-2 text-sm sm:grid-cols-[11rem_1fr_auto]"
            >
              <span className="font-medium">{d.label}</span>
              <span className="order-last col-span-2 text-ink-2 sm:order-none sm:col-span-1">
                {d.reason}
                <Cite ids={d.claim_ids} />
              </span>
              <span className="text-right text-ink-2 tabular-nums">
                {d.level === null ? `0–${d.weight}` : Math.round(d.points * 10) / 10}
                <span className="text-ink-3"> of {d.weight}</span>
              </span>
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

function Stat({
  label,
  note,
  children,
}: {
  label: string;
  note: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-sm text-ink-2">{label}</dt>
      <dd>
        <span className="block text-xl font-semibold tabular-nums">{children}</span>
        <span className="mt-0.5 block text-sm text-ink-3">{note}</span>
      </dd>
    </div>
  );
}

const ACTOR_TONE: Record<Actor, string> = {
  agent: "bg-agent-soft text-agent",
  together: "bg-sunk text-ink-2",
  you: "bg-you-soft text-you",
};

function Steps({ slug, path }: { slug: string; path: GuidePath }) {
  const { done, toggle } = useProgress(slug, path.key);
  const steps = path.steps;
  const finished = steps.filter((s) => done.has(s.id)).length;
  const next = steps.find((s) => !done.has(s.id));
  return (
    <section id="steps" aria-labelledby="steps-title" className="mt-12">
      <div className="sticky top-0 z-10 -mx-5 border-b border-line bg-paper px-5 py-3 sm:-mx-8 sm:px-8">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6">
          <h2 id="steps-title" className="text-xl font-semibold">
            {finished === 0 ? "Start here" : "Steps"}
          </h2>
          <p className="text-sm text-ink-2 tabular-nums" role="status">
            {finished} of {steps.length} done
            {next && finished > 0 && (
              <>
                {" · Next: "}
                <a href={`#${next.id}`} className="link">
                  {next.title}
                </a>
              </>
            )}
          </p>
        </div>
      </div>
      <ol>
        {steps.map((step, index) => (
          <StepRow
            key={step.id}
            step={step}
            number={index + 1}
            done={done.has(step.id)}
            onToggle={() => toggle(step.id)}
          />
        ))}
      </ol>
    </section>
  );
}

function StepRow({
  step,
  number,
  done,
  onToggle,
}: {
  step: Step;
  number: number;
  done: boolean;
  onToggle: () => void;
}) {
  const waited = step.wait && waitSpan(step.wait);
  return (
    <li id={step.id} className="border-b border-line py-6">
      <div className="grid gap-x-8 gap-y-4 md:grid-cols-[minmax(0,1fr)_13rem]">
        <div className="flex min-w-0 gap-4">
          <input
            type="checkbox"
            checked={done}
            onChange={onToggle}
            aria-label={`Step ${number} done: ${step.title}`}
            className="mt-1 size-5 shrink-0 accent-ink"
          />
          <div className="min-w-0 flex-1">
            <h3 className={`text-base font-semibold ${done ? "text-ink-3 line-through" : ""}`}>
              {number}. <Inline text={step.title} />
            </h3>
            <div className="mt-2 max-w-prose text-ink-2">
              <RichText text={step.detail} after={<Cite ids={step.claim_ids} />} />
            </div>
            <p className="mt-3 max-w-prose text-sm">
              <span className="font-medium">Done when: </span>
              <span className="text-ink-2">
                <Inline text={step.done_when} />
              </span>
            </p>
            {step.url && (
              <a
                href={step.url}
                target="_blank"
                rel="noreferrer"
                className="link mt-3 inline-flex items-center gap-1.5 text-sm break-all"
              >
                {step.url.replace(/^https:\/\/(www\.)?/, "").replace(/\/$/, "")}
                <ExternalLink className="size-3.5 shrink-0" aria-label="(opens in a new tab)" />
              </a>
            )}
            {step.agent_prompt && <AgentPrompt text={step.agent_prompt} />}
          </div>
        </div>
        <div className="flex flex-wrap gap-x-6 gap-y-2 pl-9 text-sm md:flex-col md:pl-0">
          <p>
            <span className={`inline-block rounded px-2 py-0.5 font-medium ${ACTOR_TONE[step.actor]}`}>
              {ACTORS[step.actor]}
            </span>
          </p>
          <p className="text-ink-2">{step.actor_reason}</p>
          <p className="tabular-nums">
            {effort(step.effort)}
            <span className="text-ink-3">{step.recurring ? " each time" : " of work"}</span>
          </p>
        </div>
      </div>
      {step.wait && (
        <div className="mt-5 ml-9 flex items-center gap-3 rounded-md bg-wait-soft px-3 py-2.5 text-sm">
          <span
            className={`h-4 w-8 shrink-0 rounded-[2px] ${waited ? "hatch" : "border border-dashed border-wait"}`}
            aria-hidden
          />
          <p>
            <span className="font-medium">Then wait: {withoutStop(step.wait.label)}.</span>{" "}
            {waited
              ? `${waited}${step.wait.basis === "first_hand" ? ", as reported by developers" : ""}.`
              : "The provider publishes no time."}
            <Cite ids={step.wait.claim_ids} />
          </p>
        </div>
      )}
    </li>
  );
}

function AgentPrompt({ text }: { text: string }) {
  return (
    <div className="relative mt-4 rounded-md border border-line bg-panel">
      <details>
        <summary className="py-2 pr-24 pl-3 text-sm font-medium">
          Prompt for your coding agent
        </summary>
        <pre className="max-h-96 overflow-auto border-t border-line px-3 py-3 font-mono text-[0.8125rem] leading-relaxed whitespace-pre-wrap text-ink-2">
          {text}
        </pre>
      </details>
      <CopyButton
        text={text}
        className="absolute top-1 right-1 inline-flex h-7 items-center gap-1.5 rounded px-2 text-sm text-ink-2 hover:bg-sunk hover:text-ink"
      >
        Copy
      </CopyButton>
    </div>
  );
}
