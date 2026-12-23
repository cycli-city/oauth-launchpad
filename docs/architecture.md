# Architecture

## The shape of it

```mermaid
flowchart LR
  dev([Developer]) --> web[Next.js]
  web -->|same origin, /api| api[FastAPI]
  api -->|queue a run| pg[(Postgres)]
  worker[Worker] -->|lease, checkpoint, events| pg
  api -->|stream events| web
  worker --> pipe[Research pipeline]
  pipe -->|tools| net[Guarded fetcher]
  net --> docs[(Provider docs)]
  pipe -->|gateway| model[Claude]
  lib[Reviewed library, JSON] -->|seed| pg
```

One deployable API process contains the worker by default. `launchpad worker` runs it separately
when research needs its own machine. Both talk only through Postgres.

| Folder | Holds | Knows about |
|---|---|---|
| `domain/` | Claims, verification gates, scoring, guide schema | Nothing else. Pure functions |
| `net/` | URL guard, fetcher, page extraction | The web |
| `llm/` | One gateway interface, two implementations | The model |
| `agents/` | Prompts, tools, the run's workspace | domain, net, llm |
| `orchestrator/` | DAG executor, pipeline, worker | agents, db |
| `db/` | Tables, queue, guide storage | Postgres |
| `api/` | HTTP, limits, event stream | db |
| `library/` | Reviewed guides, review files, re-verification | all of the above |

## The pipeline

```mermaid
flowchart LR
  identify --> discover
  discover -.-> docs[docs] & approval[approval]
  docs -.-> probe
  probe -.-> verify
  approval -.-> verify
  verify -.-> synthesize
```

All stages need `identify` to succeed. Dotted lines mean "wait until it is over, whatever the
outcome", which is what lets a run lose a specialist and still publish an honest, partial guide.

| Stage | Model? | Does |
|---|---|---|
| `identify` | yes, with search | Finds the product, its docs and its official domains |
| `discover` | no | Reads RFC 8414 and OpenID metadata documents |
| `docs` | yes, with search | Registration, redirect rules, endpoints, scopes, tokens |
| `approval` | yes, with search | Limits before approval, review, paperwork, rejections, listing |
| `probe` | no | Calls the found endpoints with an app id that cannot exist |
| `verify` | yes, no tools | Reads each claim against its quote and tries to reject it |
| `synthesize` | yes, no tools | Writes the guide from surviving claims; code checks and prices it |

`docs` and `approval` run side by side because they read different pages. `probe` waits for `docs`
because it calls the endpoints that agent finds.

### What happens when things go wrong

| Failure | Behaviour |
|---|---|
| Model busy, page times out | Retried with backoff, up to the stage's limit |
| A specialist fails for good | The run goes on. The guide is marked incomplete and names what is missing |
| The checker is down | Claims stay `unverified`, which the score treats as unknown |
| The worker dies | Its lease runs out, another worker resumes from the last finished stage |
| A run keeps killing workers | Given up after three pick-ups |
| Stopped by a usage limit | "Continue from where it stopped" keeps finished stages and already-read claims |
| Too few facts survive | No guide. The run page says why |

## Evidence

A claim passes through these gates in order. All but the fourth are plain code.

1. **Anchored.** The cited page was really retrieved, and the quote is in its stored text. Matching
   ignores formatting. A small copying slip is replaced by the page's own words, but never when a
   number differs.
2. **Figures.** Every duration in the claim is in the quote. "2 to 4 weeks" cannot be made up.
3. **Authority.** Only the provider's own pages can say what the provider requires. From anywhere
   else, "required" becomes "reported".
4. **Independent reading.** A second model call sees only the claim, the quote and the text around
   it. It can reject the claim, or reword it to what the page supports, and its wording goes back
   through gates 1 and 2.
5. **Conflict.** Two different token endpoints cannot both be right. The better source wins; a tie
   is shown as disputed.

Gates 1 to 3 run while the agent is still working. A refused claim comes back as a tool error with the
reason, so the agent fixes the quote or drops the claim.

The writer then gets only surviving claims. Its draft is refused, with a list of problems, if it
cites a claim that does not exist or states a duration its claims do not contain. After two
revisions, whatever is still unsupported is cut.

### What counts as official

Tier 1 follows from a list of the provider's domains, so that list must not be a model's opinion.
An extra domain is accepted only if a page already known to be the provider's links to it. That is
how `slack.dev` and `facebook.com` were accepted for Slack and Instagram.

## Scoring

Difficulty belongs to a **path**, not to a provider: sending mail through Gmail and reading it are
different projects. For each path a model picks values such as `review: full` and cites claims.
Fixed rules turn values into points (100 in total, listed on the How it works page).

- **Stated** facts count in full.
- **Implied** facts count and lower confidence. Providers document the reviews they have, not the
  ones they lack, so "no review" is usually implied.
- **Unknown** facts widen the score into a range.

Hands-on time is the sum of fixed ranges per kind of step. They are our estimates and labelled so.
Waiting time is only ever quoted.

## Security

Everything fetched is hostile until shown otherwise.

| Risk | Defence |
|---|---|
| Server-side request forgery | Only public hostnames on standard ports. All DNS answers must be public, and the connection is pinned to the checked address. Every redirect is checked again |
| Prompt injection from a page | Tools have no side effects. An agent can only visit URLs from search results, links it has seen, or official domains, so a page cannot make it send data elsewhere. What it writes still has to pass the gates |
| A lookalike posing as official | Domains must be linked from the provider's own site |
| Model output in the page | Rendered as text through a small formatter that never produces HTML or links |
| Running up the bill | Limits per client, per day and at once. Identical requests join one run |
| Personal data | No accounts. Client addresses are stored only as a keyed hash |

Probes use an app id that cannot exist, call each endpoint once, and never sign in, submit a form or
accept terms.

## Data

Research is normalised for querying: `research_runs`, `node_executions`, `source_documents`,
`evidence_claims`, `research_events`. Guides are immutable JSON snapshots in `guide_versions`, so a
link keeps showing what its reader was sent. `guides.card` repeats the few fields the library needs.
A partial unique index allows one live run per app.
