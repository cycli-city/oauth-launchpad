import { daysSpan, effort, waiting, withoutStop } from "@/lib/format";
import type { Timeline } from "@/lib/schema";

/** A focused day, so work and waiting share one axis. */
const WORKDAY = 6 * 60;
const LONGEST = 365;
const TICKS: [number, string][] = [
  [1, "1 day"],
  [7, "1 week"],
  [30, "1 month"],
  [120, "4 months"],
];

/** Minutes and months on one axis need a log scale; the labels carry the actual values. */
function scale(value: number): number {
  return Math.log1p(value * 24) / Math.log1p(LONGEST * 24);
}

/**
 * The product's one picture: how much of the road is your work (solid), how much is waiting for the
 * provider (hatched), and where nobody can say (dashed).
 */
export function PathStrip({ timeline, large = false }: { timeline: Timeline; large?: boolean }) {
  const work = timeline.hands_on.high / WORKDAY;
  const total = work + timeline.wait_max_days;
  const end = scale(total) * 100;
  const workEnd = timeline.wait_max_days ? Math.max(8, (scale(work) / scale(total)) * end) : end;
  const wait = waiting(timeline);
  const label = `Hands-on ${effort(timeline.hands_on)}. Waiting: ${wait.value}.`;
  return (
    <div role="img" aria-label={label}>
      <div className={`${large ? "h-4" : "h-2.5"} flex w-full overflow-hidden rounded-[3px] bg-sunk`}>
        <div className="h-full bg-ink" style={{ width: `${workEnd}%` }} />
        {timeline.wait_max_days > 0 && (
          <div className="hatch h-full" style={{ width: `${end - workEnd}%` }} />
        )}
        {timeline.open_ended && <div className="hatch-open h-full min-w-10 flex-1" />}
      </div>
      {large && (
        <div className="relative mt-1 h-5 text-xs text-ink-3" aria-hidden>
          {TICKS.map(([at, name]) => (
            <span
              key={name}
              className="absolute top-0 -translate-x-1/2 whitespace-nowrap before:mx-auto before:mb-0.5 before:block before:h-1 before:w-px before:bg-line-strong"
              style={{ left: `${scale(at) * 100}%` }}
            >
              {name}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function StripLegend({ timeline }: { timeline: Timeline }) {
  const wait = waiting(timeline);
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-ink-2">
      <li className="flex items-center gap-2">
        <span className="size-3 rounded-[2px] bg-ink" aria-hidden />
        Your work: {effort(timeline.hands_on)}
      </li>
      {timeline.wait_max_days > 0 && (
        <li className="flex items-center gap-2">
          <span className="hatch size-3 rounded-[2px]" aria-hidden />
          Waiting: {daysSpan(timeline.wait_min_days, timeline.wait_max_days).toLowerCase()}
        </li>
      )}
      {timeline.open_ended && (
        <li className="flex items-center gap-2">
          <span className="size-3 rounded-[2px] border border-dashed border-wait" aria-hidden />
          No published time: {timeline.unknown_waits.map(withoutStop).join("; ")}
        </li>
      )}
      {timeline.basis === "none" && <li>{wait.note}</li>}
    </ul>
  );
}
