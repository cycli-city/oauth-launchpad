"use client";

import { useCallback, useSyncExternalStore } from "react";

const EVENT = "launchpad:progress";
const EMPTY = "[]";
/** Used when storage is blocked, so ticking a step still works until the page is closed. */
const memory = new Map<string, string>();

function read(key: string): string {
  try {
    return localStorage.getItem(key) ?? memory.get(key) ?? EMPTY;
  } catch {
    return memory.get(key) ?? EMPTY;
  }
}

function subscribe(notify: () => void): () => void {
  window.addEventListener("storage", notify);
  window.addEventListener(EVENT, notify);
  return () => {
    window.removeEventListener("storage", notify);
    window.removeEventListener(EVENT, notify);
  };
}

function parse(raw: string): string[] {
  try {
    const value: unknown = JSON.parse(raw);
    return Array.isArray(value) ? value.filter((v) => typeof v === "string") : [];
  } catch {
    return [];
  }
}

/**
 * Which steps are done, kept in this browser. Guides are shared links without accounts, so one
 * reader's ticks must not show up for another.
 */
export function useProgress(guide: string, path: string) {
  const key = `launchpad:${guide}:${path}`;
  const raw = useSyncExternalStore(
    subscribe,
    () => read(key),
    () => EMPTY,
  );
  const done = new Set(parse(raw));
  const toggle = useCallback(
    (id: string) => {
      const next = new Set(parse(read(key)));
      if (!next.delete(id)) next.add(id);
      const value = JSON.stringify([...next]);
      memory.set(key, value);
      try {
        localStorage.setItem(key, value);
      } catch {
        // Storage is full or blocked; memory still has it.
      }
      window.dispatchEvent(new Event(EVENT));
    },
    [key],
  );
  return { done, toggle };
}
