"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { BANDS, bandLabel, category, effort, scoreLabel, waiting } from "@/lib/format";
import type { Filters, Sort } from "@/lib/library";
import type { Band, GuideCard } from "@/lib/schema";

import { PathStrip } from "./path-strip";

const CATEGORIES = [
  "developer_tools",
  "productivity",
  "communication",
  "crm_sales",
  "marketing_social",
  "finance",
  "support",
  "data_storage",
  "design_media",
  "commerce",
  "hr",
];

function Choice({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-ink-2">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-8 rounded-md border border-line bg-panel px-2 text-ink hover:border-line-strong"
      >
        {children}
      </select>
    </label>
  );
}

export function Library({
  guides,
  total,
  filters,
  onFilters,
  searching,
  onReset,
}: {
  guides: GuideCard[];
  total: number;
  filters: Filters;
  onFilters: (filters: Filters) => void;
  searching: boolean;
  onReset: () => void;
}) {
  const filtered = guides.length !== total;
  return (
    <section id="library" aria-labelledby="library-title" className="page">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 pb-4">
        <h2 id="library-title" className="text-xl font-semibold">
          Library{" "}
          <span className="font-normal text-ink-3 tabular-nums" role="status">
            {filtered ? `${guides.length} of ${total}` : total}
          </span>
        </h2>
        <div className="flex flex-wrap gap-x-4 gap-y-2">
          <Choice
            label="Difficulty"
            value={filters.difficulty}
            onChange={(v) => onFilters({ ...filters, difficulty: v as Band | "any" })}
          >
            <option value="any">Any</option>
            {Object.entries(BANDS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Choice>
          <Choice
            label="Review"
            value={filters.review}
            onChange={(v) => onFilters({ ...filters, review: v as Filters["review"] })}
          >
            <option value="any">Any</option>
            <option value="none">Not needed</option>
            <option value="needed">Needed</option>
          </Choice>
          <Choice
            label="Category"
            value={filters.category}
            onChange={(v) => onFilters({ ...filters, category: v })}
          >
            <option value="any">All</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {category(c)}
              </option>
            ))}
          </Choice>
          <Choice
            label="Sort"
            value={filters.sort}
            onChange={(v) => onFilters({ ...filters, sort: v as Sort })}
          >
            <option value="name">Name</option>
            <option value="easiest">Easiest first</option>
            <option value="fastest">Fastest first</option>
            <option value="newest">Newest first</option>
          </Choice>
        </div>
      </div>
      {guides.length === 0 ? (
        <div className="panel px-6 py-12 text-center">
          <p className="font-medium">
            {total === 0 ? "The library is empty" : "No guide matches"}
          </p>
          <p className="mx-auto mt-1 max-w-md text-sm text-ink-2">
            {total === 0
              ? "Run the seed command to add the curated guides, or research an app above."
              : searching
                ? "Press Get the guide above to have it researched, or clear the search."
                : "Try fewer filters."}
          </p>
          {total > 0 && (
            <button type="button" onClick={onReset} className="btn mt-4">
              Clear search and filters
            </button>
          )}
        </div>
      ) : (
        <ul className="panel divide-y divide-line overflow-hidden">
          {guides.map((guide) => (
            <Row key={guide.slug} guide={guide} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Row({ guide }: { guide: GuideCard }) {
  const wait = waiting(guide.timeline);
  return (
    <li className="relative grid gap-x-8 gap-y-3 px-5 py-4 transition-colors hover:bg-sunk md:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h3 className="font-semibold">
            <Link href={`/guides/${guide.slug}`} className="after:absolute after:inset-0">
              {guide.name}
            </Link>
          </h3>
          <span className="text-sm text-ink-3">{category(guide.category)}</span>
          {guide.origin === "generated" && (
            <span className="text-sm text-ink-3">Researched live, not reviewed</span>
          )}
        </div>
        <p className="mt-1 line-clamp-2 text-sm text-ink-2">{guide.verdict}</p>
      </div>
      <div className="self-center">
        <PathStrip timeline={guide.timeline} />
        <dl className="mt-2.5 grid grid-cols-[4.5rem_1fr_1fr] gap-4 text-sm">
          <div>
            <dt className="text-xs text-ink-3">Difficulty</dt>
            <dd className="tabular-nums" title={bandLabel(guide.assessment)}>
              {scoreLabel(guide.assessment)}
              <span className="text-ink-3"> / 100</span>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-3">Your work</dt>
            <dd className="tabular-nums">{effort(guide.timeline.hands_on)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-3">Waiting</dt>
            <dd className="tabular-nums">{wait.value}</dd>
          </div>
        </dl>
      </div>
    </li>
  );
}
