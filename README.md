# OAuth Launchpad

[![CI](https://github.com/cycli-city/oauth-launchpad/actions/workflows/ci.yml/badge.svg)](https://github.com/cycli-city/oauth-launchpad/actions/workflows/ci.yml)

Look up an app and see what it takes to launch an OAuth integration with it: the setup steps, the
wait for approval, what usually goes wrong, and what an agent can do for you. If there is no guide
yet, agents research the app while you watch and give you a link to share.

**[Live demo](https://oauth-launchpad-t4o3.onrender.com)** · [Architecture](docs/architecture.md) ·
[Decisions](docs/decisions.md) · [Verification report](docs/verification-report.md)

The demo runs on free hosting, so the first visit can take a minute or two to wake it. Live research
is switched off there because each run costs money. Step through a
[recorded run](https://oauth-launchpad-t4o3.onrender.com/runs/82b5bc08-d8f4-4a94-bfbb-d42807d9eff4)
instead, or [run it yourself](#run-it).

![The guide for Instagram](docs/images/guide.png)

## The problem

A developer building an AI agent wants users to connect an app. Nothing tells them up front whether
that takes an afternoon or a quarter, for three reasons:

- **Difficulty depends on what you build, not on the provider.** Sending mail through Gmail needs a
  review. Reading it also needs an outside security assessment every year.
- **Three approvals get mixed up:** the provider verifying your app, a marketplace listing, and each
  customer's own administrator.
- **Timelines are folklore.** Providers rarely publish them, and blog posts repeat each other.

So a guide here has one to three *paths*, keeps your work apart from the provider's, and shows where
every statement comes from. Where nobody has published an answer, it says so.

## What you get

- **Reviewed guides** for GitHub, Slack, Gmail and Instagram, picked because they are hard in
  different ways.
- **Live research** for any other app, by name or website, in about five minutes. You see every
  search, page and claim as it is saved, including the ones that get refused.
- **Guides to work through and share:** steps with a "done when", who does what, prompts for your
  coding agent, a permanent link, and a Markdown copy at `/api/guides/<app>.md`.
- **A queue** of well-known apps that Composio has no shared OAuth app for, where a developer has no
  choice but to go through setup. That is the order to build out 100 guides.

## How it works

```mermaid
flowchart LR
  identify --> discover
  discover --> docs & approval
  docs --> probe
  probe & approval --> verify
  verify --> synthesize
```

Agents read. **Code decides what counts.**

- A claim is saved only if its quote is found in the page the agent read.
- Only the provider's own pages can say what the provider requires.
- A duration appears only if a source states it.
- A second model call, which sees nothing but the quote and its surroundings, tries to reject each
  claim.
- Scores, times and confidence follow fixed rules. No model writes them.

Runs are durable: stages are checkpointed in Postgres, a crashed worker's run is picked up by
another, and a failed specialist leaves a partial guide that says what is missing.

![The recorded research run on Webflow](docs/images/run.png)

## Run it

With Docker:

```bash
cp .env.example .env    # add ANTHROPIC_API_KEY for live research, or leave it empty
docker compose up --build
```

Open http://localhost:3000.

<details>
<summary>Without Docker</summary>

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and Postgres 16.

```bash
createuser launchpad --pwprompt --createdb    # password: launchpad
createdb launchpad --owner launchpad
make setup
make dev-api    # http://localhost:8000
make dev-web    # http://localhost:3000, in a second terminal
```

</details>

**No API key?** If you are signed in to Claude Code, run without Docker and put
`LAUNCHPAD_GATEWAY=claude_code` in `backend/.env`. Runs then count against your Claude plan. This is
for local use only.

Settings are explained in [.env.example](.env.example). From `backend/`, with `uv run`:

| Command | Does |
|---|---|
| `launchpad research "Xero"` | Researches an app and prints progress |
| `launchpad verify-library` | Fetches every cited page again and looks for every quote |
| `launchpad review slack` | Applies a review file to a guide's research and writes it again |
| `launchpad probe github` | Repeats a reviewed guide's endpoint checks from your network |
| `launchpad record <run>` | Saves a finished run, to be shown where live research is off |

### Deploy

On Render, choose New > Blueprint and pick this repository. [render.yaml](render.yaml) sets up the
database, API and website. The website's `API_URL` is the API's public address, so it is filled in
once the API exists. The website also runs on Vercel, with `frontend` as the root directory and the
same two settings.

## Tests

```bash
make lint
make test    # needs a launchpad_test database
make e2e     # needs a launchpad_e2e database; starts everything itself
```

- **170 backend tests.** The gates, scoring, SSRF guard and graph as units, then the pipeline, queue
  and API on a real Postgres with a scripted model and a made-up provider. That provider's page
  contains a prompt injection, and the scripted agent falls for it, to show that the tools stop it.
- **18 frontend tests and 22 browser tests**, on desktop and phone, with accessibility checks in
  light and dark.

No test calls a model or a provider.

## Verification

The four reviewed guides hold 465 claims: 423 verified, 24 observed by calling the provider, 15
reported without an official source, 1 inferred, and 2 rejected and kept only for the record. On 23
December 2026 every one of the 498 quotes was still on its page. The
[full report](docs/verification-report.md) lists each claim. A sample worth checking by hand:

| Claim | Official source | Result | Notes |
|---|---|---|---|
| New GitHub apps only support expiring tokens from 5 January 2027 | [Registering a GitHub App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app) | Verified | Older tutorials that skip token refresh will break |
| Any user can install a public GitHub App | [Public or private](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/making-a-github-app-public-or-private) | Verified | The evidence for "no review" |
| Gmail restricted scopes need a security assessment every 12 months | [Annual recertification](https://support.google.com/cloud/answer/13463816) | Verified | Sending mail does not |
| Slack reviews a new listing in up to 10 business days, then up to 10 weeks | [Review guide](https://docs.slack.dev/slack-marketplace/slack-marketplace-review-guide) | Verified | The first draft missed the first stage |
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
- **All research so far ran through Claude Code.** The Anthropic API gateway is tested against
  canned responses and has not made a real run yet.
- **Hands-on times are our estimates.** They are the same for every provider and have not been
  measured.
- **The library's review pass was done with an AI assistant**, working from the sources and from the
  author's own account of Meta's review. No provider or outside expert has checked the guides.
- **A page behind a login cannot be read.** Parts of Meta's and Slack's setup are only visible in
  their consoles.
- **Guides age.** `verify-library` finds quotes that have disappeared, but nothing runs it on a
  schedule yet.
- **The verifier is a model too.** It shares blind spots with the researchers. The code gates do not.

## Next

Scheduled re-verification that flags changed pages. Screenshots of console steps. A browser agent
that fills in the registration form and stops before "Create". Measured step times from readers.
