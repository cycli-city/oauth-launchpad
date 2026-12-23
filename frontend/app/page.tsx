import { Launcher } from "@/components/launcher";
import { Problem } from "@/components/problem";
import { api, ApiError } from "@/lib/api";
import { guideList, metaSchema, runList } from "@/lib/schema";

export const dynamic = "force-dynamic";

async function load() {
  try {
    return await Promise.all([
      api("/api/guides", guideList),
      api("/api/runs", runList),
      api("/api/meta", metaSchema),
    ]);
  } catch (error) {
    if (error instanceof ApiError) return null;
    throw error;
  }
}

export default async function Home() {
  const loaded = await load();
  if (loaded === null) {
    return (
      <Problem title="The library can't be reached">
        <p>The research service isn&apos;t answering. Wait a moment and reload the page.</p>
      </Problem>
    );
  }
  const [{ guides }, { runs }, meta] = loaded;
  return (
    <Launcher
      guides={guides}
      runs={runs}
      live={{ on: meta.live_research, reason: meta.live_research_reason }}
    />
  );
}
