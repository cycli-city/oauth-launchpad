import { NEXT_UP } from "@/lib/next-up";
import type { GuideCard } from "@/lib/schema";

export function NextUp({
  known,
  onPick,
}: {
  known: GuideCard[];
  onPick: (app: string) => void;
}) {
  const have = new Set(known.map((g) => g.name.toLowerCase()));
  const apps = NEXT_UP.filter((app) => !have.has(app.toLowerCase()));
  if (apps.length === 0) return null;
  return (
    <section aria-labelledby="next-title" className="page mt-16">
      <h2 id="next-title" className="text-xl font-semibold">
        Not researched yet
      </h2>
      <p className="mt-1 max-w-prose text-sm text-ink-2">
        Apps with OAuth that{" "}
        <a
          href="https://docs.composio.dev/toolkits/managed-auth"
          target="_blank"
          rel="noreferrer"
          className="link"
        >
          Composio
        </a>{" "}
        has no shared app for, so you would have to register your own. Pick one to have it
        researched.
      </p>
      <ul className="mt-4 flex flex-wrap gap-2">
        {apps.map((app) => (
          <li key={app}>
            <button
              type="button"
              onClick={() => onPick(app)}
              className="h-8 rounded-md border border-line px-2.5 text-sm text-ink-2 transition-colors hover:border-line-strong hover:text-ink"
            >
              {app}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
