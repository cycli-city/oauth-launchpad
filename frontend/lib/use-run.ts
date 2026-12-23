"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useReducer, useState } from "react";

import { api } from "./api";
import { applyEvents, initialView, type RunView } from "./run-state";
import { runDetail, type RunDetail, runEvent, type RunEvent } from "./schema";

const ACTIVE = new Set(["queued", "running"]);

/** A run's stored state plus its live event stream, reconnecting from the last event seen. */
export function useRun(initial: RunDetail) {
  const [view, dispatch] = useReducer(
    (state: RunView, events: RunEvent[]) => applyEvents(state, events),
    initial,
    initialView,
  );
  const [connected, setConnected] = useState(true);
  const [ended, setEnded] = useState(false);
  const { data: run, refetch } = useQuery({
    queryKey: ["run", initial.id],
    queryFn: () => api(`/api/runs/${initial.id}`, runDetail),
    initialData: initial,
    // The stream carries progress; this catches a cancel or an end the stream missed.
    refetchInterval: (query) => (ACTIVE.has(query.state.data?.status ?? "") ? 5000 : false),
  });

  useEffect(() => {
    const stream = new EventSource(`/api/runs/${initial.id}/events`);
    // Events arrive in bursts, and a replay sends hundreds; one update per frame is enough.
    let waiting: RunEvent[] = [];
    let frame = 0;
    const flush = () => {
      frame = 0;
      const batch = waiting;
      waiting = [];
      dispatch(batch);
    };
    stream.onopen = () => setConnected(true);
    stream.onmessage = (message: MessageEvent<string>) => {
      const event = runEvent.safeParse(JSON.parse(message.data));
      if (!event.success) return;
      waiting.push(event.data);
      frame ||= requestAnimationFrame(flush);
    };
    stream.onerror = () => setConnected(false);
    stream.addEventListener("end", () => {
      stream.close();
      setEnded(true);
      void refetch();
    });
    return () => {
      stream.close();
      cancelAnimationFrame(frame);
    };
  }, [initial.id, refetch]);

  return { run, view, connected: connected || ended, active: ACTIVE.has(run.status) };
}
