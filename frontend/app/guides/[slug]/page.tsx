import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cache } from "react";

import { GuideView } from "@/components/guide-view";
import { Problem } from "@/components/problem";
import { api, ApiError } from "@/lib/api";
import { guideResponse } from "@/lib/schema";

interface Props {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ path?: string | string[]; version?: string | string[] }>;
}

const load = cache(async (slug: string, version: string) => {
  try {
    return await api(`/api/guides/${encodeURIComponent(slug)}${version}`, guideResponse);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) return "missing";
    if (error instanceof ApiError) return "down";
    throw error;
  }
});

function versionQuery(value: string | string[] | undefined): string {
  return typeof value === "string" && /^[1-9]\d{0,5}$/.test(value) ? `?version=${value}` : "";
}

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const data = await load((await params).slug, versionQuery((await searchParams).version));
  if (typeof data === "string") return { title: "Guide" };
  const title = `${data.guide.provider.name}: OAuth setup and approval`;
  return {
    title,
    description: data.guide.verdict,
    openGraph: { title, description: data.guide.verdict, type: "article" },
  };
}

export default async function GuidePage({ params, searchParams }: Props) {
  const query = await searchParams;
  const data = await load((await params).slug, versionQuery(query.version));
  if (data === "missing") notFound();
  if (data === "down") {
    return (
      <Problem title="This guide can't be loaded">
        <p>The research service isn&apos;t answering. Wait a moment and reload the page.</p>
      </Problem>
    );
  }
  const path = typeof query.path === "string" ? query.path : data.guide.default_path;
  return <GuideView data={data} pathKey={path} />;
}
