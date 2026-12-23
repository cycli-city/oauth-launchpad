# OAuth Launchpad

Look up an app and see what it takes to launch an OAuth integration with it: the setup steps, the
wait for approval, what usually goes wrong, and what an agent can do for you. If there is no guide
yet, agents research the app while you watch and give you a link to share.

**Live demo:** https://oauth-launchpad-t4o3.onrender.com (free hosting, so the first visit after a
quiet spell can take a minute or two to wake up)

## The problem

A developer building an AI agent wants users to connect an app. Nothing tells them up front whether
that takes an afternoon or a quarter. Three things make it hard to find out:

- **Difficulty depends on what you build, not on the provider.** Sending mail through Gmail needs a
  review. Reading it also needs an outside security assessment every year.
- **Three approvals get mixed up:** the provider verifying your app, a marketplace listing, and each
  customer's own administrator.
- **Timelines are folklore.** Providers rarely publish them, and blog posts repeat each other.

So a guide here has one to three *paths*, keeps your work apart from the provider's, and shows where
every statement comes from. Where nobody has published an answer, it says so.

## What you get

- **A library** of reviewed guides: GitHub, Slack, Gmail and Instagram, picked because they are hard
  in different ways.
- **Live research** for any other app, by name or website. It takes about five minutes. You see
  every search, page and claim as it is saved, including the ones that get refused.
- **Guides you can work through and share.** Steps with a "done when", who does what, prompts for
  your coding agent, a permanent link, and a Markdown copy at `/api/guides/<app>.md`.
- **A queue** of well-known apps that Composio has no shared OAuth app for, which is where a
  developer has no choice but to go through setup. That is the order we would build out 100 guides.

## How it works

Seven stages, three of them plain code, run as a graph with checkpoints:

```
identify ─ discover ─┬─ docs ─── probe ─┬─ verify ─ synthesize
                     └─ approval ───────┘
```

Agents read. **Code decides what counts.**

- A claim is saved only if its quote is found word for word in the page the agent read.
- Only the provider's own pages can say what the provider requires.
- A duration appears only if a source states it.
- A second model call, which sees nothing but the quote and its surroundings, tries to reject each
  claim.
- Scores, times and confidence are worked out by fixed rules. No model writes them.

More in [docs/architecture.md](docs/architecture.md). The trade-offs are in
[docs/decisions.md](docs/decisions.md).

## Run it

You need Docker, and an [Anthropic API key](https://platform.claude.com/) for live research. Without
a key the library still works.

```bash
cp .env.example .env    # add ANTHROPIC_API_KEY
docker compose up --build
```

Open http://localhost:3000.

### Without Docker

Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and Postgres 16.

```bash
createuser launchpad --pwprompt --createdb    # password: launchpad
createdb launchpad --owner launchpad
make setup
make dev-api    # http://localhost:8000
make dev-web    # http://localhost:3000, in a second terminal
```

No API key, but signed in to Claude Code? Put `LAUNCHPAD_GATEWAY=claude_code` in `backend/.env`.
Each run then counts against your Claude plan. This is for local use only.

### From a terminal

Run these in `backend/` with `uv run`.

| Command | Does |
|---|---|
| `launchpad research "Webflow"` | Researches an app and prints progress |
| `launchpad seed` | Publishes the reviewed library |
| `launchpad review slack` | Applies a review file to a guide's research and writes it again |
| `launchpad verify-library` | Fetches every cited page again and looks for every quote |
| `launchpad probe github` | Repeats a reviewed guide's endpoint checks from your network |
| `launchpad worker` | Runs research apart from the API |

### Settings

All in [.env.example](.env.example). The ones that matter in production are `ANTHROPIC_API_KEY`,
`RATE_LIMIT_SALT`, `TRUSTED_PROXY_HOPS` and the spending limits.

## Deploy

The API runs on any host that takes a Dockerfile. The website runs on Vercel.

1. **API and database, on Render:** New > Blueprint, choose this repository. `render.yaml` sets up
   both. Enter `ANTHROPIC_API_KEY` when asked.
2. **Website, on Vercel:** import the repository, set the root directory to `frontend`, and add
   `API_URL` (the Render address) and `SITE_URL` (the Vercel address).
3. Look up an app that is not in the library to check live research.

The demo above runs both parts on Render, with `frontend/Dockerfile` as a second web service.

`render.yaml` asks for Render's paid `starter` plan. `free` also works, but it sleeps when idle, so
the first visitor after a quiet spell can see an error for up to a minute. `TRUSTED_PROXY_HOPS` is 2
for Vercel in front of Render. If one person's runs use up everyone's hourly limit, that number is
too low.

The website passes `/api` through to the API, so the browser never sees the API's address or key.

## Tests

```bash
make test    # needs a launchpad_test database
make lint
make e2e     # needs a launchpad_e2e database; starts everything itself
E2E_BASE_URL=https://your-site make e2e    # or test a deployed site
```

168 backend tests: the evidence gates, scoring, SSRF guard and graph as units, then the pipeline,
queue and API on a real Postgres with a scripted model and a made-up provider. That provider's page
includes a prompt injection, and one scripted agent falls for it, to show that the tools stop it.
17 frontend tests and 20 browser tests (desktop and phone, with accessibility checks in light and
dark). No test calls a model or a provider.

## Verification

[docs/verification-report.md](docs/verification-report.md) lists every claim in the library with its
source and result.

The four guides hold 465 claims. 423 are verified, 24 were observed by calling the provider, 15 are
reported without an official source, 1 is inferred, and 2 were rejected and are kept only for the
record. On 23 December 2026 every one of the 498 quotes was still on its page.

A sample worth checking by hand:

| Claim | Official source | Result | Notes |
|---|---|---|---|
| New GitHub apps only support expiring tokens from 5 January 2027 | [Registering a GitHub App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app) | Verified | Older tutorials that skip token refresh will break |
| Any user can install a public GitHub App | [Public or private](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/making-a-github-app-public-or-private) | Verified | The evidence for "no review" |
| Gmail restricted scopes need a security assessment every 12 months | [Annual recertification](https://support.google.com/cloud/answer/13463816) | Verified | Sending mail does not |
| Slack's new listing review: up to 10 business days, then up to 10 weeks | [Review guide](https://docs.slack.dev/slack-marketplace/slack-marketplace-review-guide) | Verified | The first draft missed the first stage |
| Slack bars commercial distribution without an agreement | [API terms](https://slack.com/terms-of-service/api) | Verified | Easy to miss: unlisted apps install fine |
| Meta says to expect an App Review decision within a week | [Submission walkthrough](https://developers.facebook.com/documentation/resp-plat-initiatives/individual-processes/app-review/submission-guide) | Verified | See the next row |
| One team waited 15 to 20 days for each of three decisions | None: first-hand | Reported | Shown beside Meta's figure, never instead of it |

### What checking the agents' work taught us

- **An observation can be wrong too.** The agents "observed" GitHub's endpoints returning 403 and
  415. Those answers came from the proxy of the sandbox they ran in. They were removed, and the
  GitHub guide says its endpoints are untested.
- **The usual error is a dropped condition, not an invented fact.** The checker reworded 53 claims
  that were nearly right, such as a rule stated for all apps that only covers new ones.
- **Agents answer the question they are given.** They researched GitHub OAuth apps well and did not
  notice that GitHub recommends GitHub Apps instead. The review did.
- **"No review" is hard to prove.** Providers document the reviews they have. That is why facts can
  be *implied*: they count, and they cost confidence.
- **Official times and lived times differ.** Meta's "within a week" was 15 to 20 days for one team.

## Limitations

- **Setup was tried only as far as it goes without an account.** The checks open the authorization
  page, token endpoint and app console with an app id that does not exist. No app was registered and
  no review was submitted for this project.
- **Hands-on times are our estimates.** They are the same for every provider and have not been
  measured.
- **The library's review pass was done with an AI assistant**, working from the sources and from the
  author's own account of Meta's review. No provider or outside expert has checked the guides. Read
  the linked page before you rely on a rule.
- **A page behind a login cannot be read.** Parts of Meta's and Slack's setup are only visible in
  their consoles.
- **Guides age.** They carry their research date, and `verify-library` finds quotes that have
  disappeared, but nothing runs it on a schedule yet.
- **The verifier is a model too.** It shares blind spots with the researchers. The code gates do not.

## Next

Scheduled re-verification that flags changed pages. Screenshots of console steps. A browser agent
that fills in the registration form and stops before "Create". Measured step times from readers.
