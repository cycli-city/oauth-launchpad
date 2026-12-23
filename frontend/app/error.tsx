"use client";

import { Problem } from "@/components/problem";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <Problem title="This page couldn't be shown">
      <p>Something went wrong on our side. Your progress in a guide is safe in this browser.</p>
      <button type="button" className="btn mt-6" onClick={reset}>
        Try again
      </button>
    </Problem>
  );
}
