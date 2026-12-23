import type { Metadata } from "next";
import type { ReactNode } from "react";

import { StatusLabel } from "@/components/evidence";
import { Problem } from "@/components/problem";
import { ScrollArea } from "@/components/scroll-area";
import { api, ApiError } from "@/lib/api";
import { ACTORS, effort, STATUS, words } from "@/lib/format";
import { type ClaimStatus, metaSchema } from "@/lib/schema";

export const metadata: Metadata = { title: "How it works" };
export const dynamic = "force-dynamic";

const CHOICES: [string, string][] = [
  [
    "A shared app from an integration platform",
    "The platform registered an app with the provider and lets your users connect through it. Fastest to start. Your users see the platform's name on the consent screen, and you share its scopes and rate limits.",
  ],
  [
    "Your own OAuth app",
    "You register an app with the provider and get your own client id and secret. Your name is on the consent screen, and you choose the scopes. Any review is yours to pass. These guides cover this route.",
  ],
];
const APPROVALS: [string, string][] = [
  [
    "App verification or review",
    "The provider checks your app before people outside your team can use it, or before it can ask for sensitive scopes. This is the one that sets your launch date.",
  ],
  [
    "Marketplace listing",
    "The provider lists your app in its directory. It often has its own review and is often optional, so don't wait for it unless you need the listing.",
  ],
  [
    "Your customer's administrator",
    "A company can block outside apps until its own admin allows yours. It happens once per customer, after launch, and no provider review removes it.",
  ],
];

function Section({ id, title, children }: { id?: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="mt-14">
      <h2 className="text-xl font-semibold">{title}</h2>
      <div className="mt-3 space-y-4 text-ink-2 [&>p]:max-w-prose">{children}</div>
    </section>
  );
}

function Terms({ items }: { items: [string, string, ReactNode?][] }) {
  return (
    <dl className="divide-y divide-line border-y border-line">
      {items.map(([term, meaning, mark]) => (
        <div key={term} className="grid gap-x-8 gap-y-1 py-4 md:grid-cols-[18rem_1fr]">
          <dt className="font-medium text-ink">{mark ?? term}</dt>
          <dd className="max-w-prose">{meaning}</dd>
        </div>
      ))}
    </dl>
  );
}

export default async function HowItWorks() {
  let meta;
  try {
    meta = await api("/api/meta", metaSchema);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return (
      <Problem title="This page can't be loaded">
        <p>The research service isn&apos;t answering. Wait a moment and reload the page.</p>
      </Problem>
    );
  }
  return (
    <div className="page pt-10">
      <h1 className="text-3xl font-semibold sm:text-4xl">How it works</h1>
      <p className="mt-3 max-w-2xl text-lg text-ink-2">
        Agents do the reading. Code decides what counts as evidence, what a path scores and how
        long it takes.
      </p>

      <Section title="Do you need your own OAuth app?">
        <Terms items={CHOICES} />
      </Section>

      <Section title="Three approvals that get mixed up">
        <Terms items={APPROVALS} />
      </Section>

      <Section title="How far to trust a statement">
        <p>
          Each statement in a guide carries a mark you can open to see the quote behind it. A quote
          has to be found in the page the agent read before a claim is saved. Then a second model,
          which sees only the quote and the text around it, tries to reject the claim.
        </p>
        <Terms
          items={(Object.keys(STATUS) as ClaimStatus[]).map((s) => [
            STATUS[s].label,
            `${STATUS[s].meaning}.`,
            <StatusLabel key={s} status={s} />,
          ])}
        />
        <p>
          Only the provider&apos;s own pages can establish what the provider requires. A forum post,
          a blog or one team&apos;s experience is shown as reported, however sure it sounds. A
          duration is shown only if a source states it.
        </p>
      </Section>

      <Section id="score" title="How the score is added up">
        <p>
          A model picks from the values below and has to cite a claim for each. The points are
          fixed. A factor nobody could establish widens the score into a range instead of being
          guessed.
        </p>
        <ScrollArea label="Points per factor">
          <table className="w-full min-w-2xl text-left">
            <thead className="border-b border-line-strong text-sm text-ink-3">
              <tr>
                <th className="py-2 pr-6 font-medium">Factor</th>
                <th className="py-2 pr-6 text-right font-medium">Points</th>
                <th className="py-2 font-medium">From easiest to hardest</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line border-b border-line">
              {meta.dimensions.map((d) => (
                <tr key={d.key} className="align-top">
                  <th scope="row" className="py-3 pr-6 font-medium text-ink">
                    {d.label}
                  </th>
                  <td className="py-3 pr-6 text-right tabular-nums">{d.weight}</td>
                  <td className="py-3">
                    <ul className="space-y-1 text-sm">
                      {d.levels.map((level) => (
                        <li key={level.value} className="flex gap-3">
                          <span className="w-8 shrink-0 text-right text-ink-3 tabular-nums">
                            {Math.round((d.weight * level.level * 10) / 4) / 10}
                          </span>
                          {level.meaning}
                        </li>
                      ))}
                    </ul>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollArea>
      </Section>

      <Section id="time" title="How the time is estimated">
        <p>
          Your work and the provider&apos;s are counted separately. Each kind of step has a fixed
          range, which is our own estimate for a developer who has built an OAuth integration
          before. Waiting is only ever quoted from a source.
        </p>
        <ScrollArea label="Time per step">
          <table className="w-full min-w-2xl text-left">
            <thead className="border-b border-line-strong text-sm text-ink-3">
              <tr>
                <th className="py-2 pr-6 font-medium">Step</th>
                <th className="py-2 pr-6 font-medium">Your work</th>
                <th className="py-2 pr-6 font-medium">Who</th>
                <th className="py-2 font-medium">Why</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line border-b border-line text-sm">
              {meta.steps.map((s) => (
                <tr key={s.kind} className="align-top">
                  <th scope="row" className="py-2.5 pr-6 font-medium text-ink">
                    {words(s.kind)}
                  </th>
                  <td className="py-2.5 pr-6 whitespace-nowrap tabular-nums">{effort(s)}</td>
                  <td className="py-2.5 pr-6">{ACTORS[s.actor]}</td>
                  <td className="py-2.5">{s.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollArea>
      </Section>
    </div>
  );
}
