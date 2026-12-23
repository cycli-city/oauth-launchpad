/**
 * The API contract as the browser understands it. Responses are parsed, not cast, so a mismatch
 * between the two halves shows up as an error at the boundary and not as `undefined` in a page.
 */
import { z } from "zod";

export const claimStatus = z.enum([
  "verified",
  "observed",
  "reported",
  "inferred",
  "disputed",
  "unverified",
  "rejected",
]);
export type ClaimStatus = z.infer<typeof claimStatus>;

export const band = z.enum(["straightforward", "moderate", "demanding", "very_demanding"]);
export type Band = z.infer<typeof band>;

const confidence = z.enum(["high", "medium", "low"]);
const range = z.object({ low: z.number(), high: z.number() });

const source = z.object({
  id: z.string(),
  url: z.string(),
  title: z.string(),
  kind: z.string(),
  tier: z.number(),
  retrieved_at: z.string(),
  updated_hint: z.string().nullish(),
  via: z.string(),
});
export type Source = z.infer<typeof source>;

const claim = z.object({
  id: z.string(),
  topic: z.string(),
  statement: z.string(),
  modality: z.string(),
  citations: z.array(z.object({ source_id: z.string(), quote: z.string(), match: z.string() })),
  status: claimStatus,
  confidence,
  checks: z.array(z.object({ gate: z.string(), passed: z.boolean(), detail: z.string() })),
  applies_to: z.string().nullish(),
  recorded_by: z.string(),
});
export type Claim = z.infer<typeof claim>;

const cited = z.object({ text: z.string(), claim_ids: z.array(z.string()) });
export type Cited = z.infer<typeof cited>;

const wait = z.object({
  label: z.string(),
  basis: z.enum(["documented", "first_hand", "unknown"]),
  min_days: z.number().nullable(),
  max_days: z.number().nullable(),
  claim_ids: z.array(z.string()),
});
export type Wait = z.infer<typeof wait>;

const step = z.object({
  id: z.string(),
  kind: z.string(),
  title: z.string(),
  detail: z.string(),
  done_when: z.string(),
  claim_ids: z.array(z.string()),
  url: z.string().nullable(),
  agent_prompt: z.string().nullable(),
  wait: wait.nullable(),
  actor: z.enum(["agent", "together", "you"]),
  actor_reason: z.string(),
  effort: range,
  recurring: z.boolean(),
});
export type Step = z.infer<typeof step>;
export type Actor = Step["actor"];

const dimension = z.object({
  key: z.string(),
  label: z.string(),
  weight: z.number(),
  level: z.number().nullable(),
  value: z.string().nullable(),
  points: z.number(),
  reason: z.string(),
  implied: z.boolean().default(false),
  claim_ids: z.array(z.string()),
});

const assessmentBase = z.object({
  score_low: z.number(),
  score_high: z.number(),
  band_low: band,
  band_high: band,
  confidence,
  confidence_reason: z.string(),
});
const assessment = assessmentBase.extend({ dimensions: z.array(dimension) });
export type Assessment = z.infer<typeof assessmentBase>;

const timeline = z.object({
  hands_on: range,
  wait_min_days: z.number(),
  wait_max_days: z.number(),
  open_ended: z.boolean(),
  unknown_waits: z.array(z.string()),
  elapsed_min_days: z.number(),
  elapsed_max_days: z.number(),
  resubmit_elapsed_max_days: z.number().nullable(),
  basis: z.enum(["none", "documented", "first_hand", "mixed", "unknown"]),
});
export type Timeline = z.infer<typeof timeline>;

const path = z.object({
  key: z.string(),
  name: z.string(),
  choose_when: z.string(),
  outcome: z.string(),
  steps: z.array(step),
  assessment,
  timeline,
});
export type GuidePath = z.infer<typeof path>;

const verification = z.record(z.string(), z.number());

export const guideSchema = z.object({
  provider: z.object({
    name: z.string(),
    slug: z.string(),
    domain: z.string(),
    category: z.string(),
    summary: z.string(),
    oauth_support: z.enum(["yes", "partial", "no", "unknown"]),
    portal_url: z.string().nullable(),
    docs_url: z.string().nullable(),
  }),
  verdict: z.string(),
  default_path: z.string(),
  paths: z.array(path).min(1),
  oauth: z.object({
    authorization_endpoint: cited.nullable(),
    token_endpoint: cited.nullable(),
    revocation_endpoint: cited.nullable(),
    pkce: cited.nullable(),
    client_authentication: cited.nullable(),
    redirect_rules: z.array(cited),
    access_token_lifetime: cited.nullable(),
    refresh_tokens: cited.nullable(),
  }),
  scopes: z.array(
    z.object({
      name: z.string(),
      purpose: z.string(),
      sensitivity: z.enum(["standard", "elevated", "restricted", "unknown"]),
      claim_ids: z.array(z.string()),
    }),
  ),
  blockers: z.array(
    z.object({
      title: z.string(),
      symptom: z.string(),
      fix: z.string(),
      claim_ids: z.array(z.string()),
      path_keys: z.array(z.string()),
    }),
  ),
  open_questions: z.array(
    z.object({ question: z.string(), why_it_matters: z.string(), how_to_resolve: z.string() }),
  ),
  observations: z.array(
    z.object({
      name: z.string(),
      request: z.string(),
      result: z.string(),
      meaning: z.string(),
      at: z.string(),
      ok: z.boolean(),
    }),
  ),
  claims: z.array(claim),
  sources: z.array(source),
  provenance: z.object({
    origin: z.enum(["curated", "generated"]),
    generated_at: z.string(),
    run_id: z.string().nullable(),
    model: z.string().nullable(),
    complete: z.boolean(),
    missing: z.array(z.string()),
    summary: verification,
    notes: z.array(z.string()),
  }),
});
export type Guide = z.infer<typeof guideSchema>;

export const guideResponse = z.object({
  slug: z.string(),
  version: z.number(),
  latest_version: z.number(),
  published_at: z.string(),
  guide: guideSchema,
});
export type GuideResponse = z.infer<typeof guideResponse>;

const card = z.object({
  slug: z.string(),
  origin: z.enum(["curated", "generated"]),
  name: z.string(),
  domain: z.string(),
  category: z.string(),
  summary: z.string(),
  aliases: z.array(z.string()),
  oauth_support: z.string(),
  verdict: z.string(),
  path_name: z.string(),
  paths: z.number(),
  review: z.enum(["none", "lightweight", "full"]).nullable(),
  assessment: assessmentBase,
  timeline,
  verification,
  generated_at: z.string(),
  complete: z.boolean(),
});
export type GuideCard = z.infer<typeof card>;
export const guideList = z.object({ guides: z.array(card) });

export const runStatus = z.enum([
  "queued",
  "running",
  "succeeded",
  "partial",
  "failed",
  "cancelled",
]);
const runBase = z.object({
  id: z.string(),
  query: z.string(),
  status: runStatus,
  error: z.string().nullable(),
  usage: z.record(z.string(), z.number()),
  profile: z.object({ name: z.string(), domain: z.string() }).nullable(),
  guide_slug: z.string().nullable(),
  cancel_requested: z.boolean(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});
export type RunSummary = z.infer<typeof runBase>;
export const runList = z.object({ runs: z.array(runBase) });

export const nodeStatus = z.enum([
  "pending",
  "running",
  "succeeded",
  "failed",
  "skipped",
  "cancelled",
]);
export type NodeStatus = z.infer<typeof nodeStatus>;
export const runDetail = runBase.extend({
  nodes: z.array(
    z.object({
      key: z.string(),
      label: z.string(),
      status: nodeStatus,
      attempts: z.number(),
      error: z.string().nullable(),
      started_at: z.string().nullable(),
      finished_at: z.string().nullable(),
    }),
  ),
});
export type RunDetail = z.infer<typeof runDetail>;

export const runEvent = z.object({
  seq: z.number(),
  type: z.string(),
  node: z.string().nullable(),
  at: z.string(),
  data: z.record(z.string(), z.unknown()),
});
export type RunEvent = z.infer<typeof runEvent>;

export const runAccepted = z.object({
  kind: z.enum(["existing", "run"]),
  slug: z.string().nullable(),
  run_id: z.string().nullable(),
  joined: z.boolean(),
});

export const metaSchema = z.object({
  live_research: z.boolean(),
  live_research_reason: z.string().nullable(),
  pipeline: z.array(z.object({ key: z.string(), label: z.string(), needs: z.array(z.string()) })),
  dimensions: z.array(
    z.object({
      key: z.string(),
      label: z.string(),
      weight: z.number(),
      levels: z.array(z.object({ value: z.string(), level: z.number(), meaning: z.string() })),
    }),
  ),
  steps: z.array(
    z.object({
      kind: z.string(),
      low: z.number(),
      high: z.number(),
      actor: z.enum(["agent", "together", "you"]),
      reason: z.string(),
    }),
  ),
});
export type Meta = z.infer<typeof metaSchema>;
