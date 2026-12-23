"use client";

import { Check, Copy } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

export function CopyButton({
  text,
  children,
  className = "btn",
  label,
}: {
  /** The text, or a function that loads it when pressed. */
  text: string | (() => Promise<string>);
  children?: ReactNode;
  className?: string;
  label?: string;
}) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const timer = setTimeout(() => setState("idle"), 2000);
    return () => clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(typeof text === "string" ? text : await text());
      setState("done");
    } catch {
      setState("failed");
    }
  }
  const Icon = state === "done" ? Check : Copy;
  const said = { idle: null, done: "Copied", failed: "Couldn't copy" }[state];
  return (
    <button type="button" onClick={copy} className={className} aria-label={said ?? label}>
      <Icon className="size-3.5 shrink-0" aria-hidden />
      {children ? (said ?? children) : null}
      <span className="sr-only" role="status">
        {said}
      </span>
    </button>
  );
}
