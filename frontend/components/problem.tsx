import type { ReactNode } from "react";

export function Problem({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="page py-24">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <div className="mt-3 max-w-prose text-ink-2">{children}</div>
    </div>
  );
}
