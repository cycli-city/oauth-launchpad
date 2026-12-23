import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cache } from "react";

import { Problem } from "@/components/problem";
import { RunView } from "@/components/run-view";
import { api, ApiError } from "@/lib/api";
import { runDetail } from "@/lib/schema";

interface Props {
  params: Promise<{ id: string }>;
}

const load = cache(async (id: string) => {
  try {
    return await api(`/api/runs/${encodeURIComponent(id)}`, runDetail);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) return "missing";
    if (error instanceof ApiError) return "down";
    throw error;
  }
});

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const run = await load((await params).id);
  return {
    title: typeof run === "string" ? "Research" : `Researching ${run.profile?.name ?? run.query}`,
    robots: { index: false },
  };
}

export default async function RunPage({ params }: Props) {
  const run = await load((await params).id);
  if (run === "missing") notFound();
  if (run === "down") {
    return (
      <Problem title="This run can't be loaded">
        <p>
          The research service isn&apos;t answering. The run itself is saved; reload in a moment.
        </p>
      </Problem>
    );
  }
  return <RunView initial={run} />;
}
