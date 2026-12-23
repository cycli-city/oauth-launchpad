# Decisions

Short records of the choices that shaped this, and what each one costs.

### 1. Score paths, not providers

A single "Gmail is hard" is wrong for someone who only sends mail. Guides hold one to three paths,
each with its own steps, score and timeline.
**Cost:** guides are longer, and the reader has to pick first.

### 2. The model never writes a score, a time or a confidence

It picks typed facts and step kinds. Code prices them. Two guides with the same facts get the same
number, and a reader can argue with one weight instead of with a black box.
**Cost:** the step catalogue is our judgement, and a step that does not fit a kind is priced badly.

### 3. Agents act through checked tools, not one big answer

`record_claims` checks quotes on the spot, so a bad quote is corrected while the page is still in
front of the agent. Findings live in the workspace, so an agent that times out loses nothing.
**Cost:** more model turns than a single long prompt.

### 4. Our own loop on the Messages API

The pipeline is a fixed graph with checks between the steps, so a hosted agent runtime would add a
dependency without taking work away. Owning the loop gives a hard turn budget, append-only history
and search results as events. We use the basic search tool because the newer one filters results
before we could show them.
**Cost:** we maintain about 200 lines that a runtime would provide.

### 5. Two gateways

`anthropic` for deployments, `claude_code` for a developer with a signed-in Claude Code and no API
key. Agents, tools and gates are the same.
**Cost:** two adapters to keep in step. The local one cannot read pages that need JavaScript, and
its runs count against that person's plan.

### 6. Postgres is the queue

`FOR UPDATE SKIP LOCKED` with leases gives distinct work, crash recovery and one transaction for
queue and data. Redis would be a second thing to run for nothing at this scale.
**Cost:** one-second polling. Fine for minutes-long jobs, wrong for thousands per second.

### 7. Events are rows, streamed by polling

Any API process can serve any run, a page reload replays the whole run, and `Last-Event-ID` resumes
after a dropped connection. `LISTEN/NOTIFY` would be faster but breaks behind the transaction
poolers that hosted Postgres often sits behind.
**Cost:** up to half a second of delay.

### 8. Curated means reviewed, not hand-written

Library guides are real pipeline runs plus a review file: evidence to add, findings to drop, what to
cover. Added evidence passes the same gates. The review files are in the repository, so every
change is visible.
**Cost:** slower than editing the text. That is the point.

### 9. First-hand experience is not policy

One guide includes a team's own account of three Meta review rounds. It is the most useful timing in
the guide, and it is still tier 4: shown as one team's experience beside Meta's own figure.

### 10. Progress stays in the browser

Guides are shared by link without accounts, so ticks live in `localStorage`.
**Cost:** progress does not follow you to another device.

### Left out on purpose

Component library, animation library, form library: one search box and native controls did not need
them. Accounts, because nothing here is personal. A crawler, because agents only read pages they
have a reason to open.
