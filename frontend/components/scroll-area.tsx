import type { ReactNode } from "react";

/** A wide table's own scroller. Focusable, so it can be scrolled with the keyboard. */
export function ScrollArea({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="region" aria-label={label} tabIndex={0} className="overflow-x-auto">
      {children}
    </div>
  );
}
