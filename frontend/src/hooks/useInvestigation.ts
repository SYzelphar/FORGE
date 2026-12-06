import { useEffect, useRef, useState } from "react";
import { api, ApiError, subscribeToEvents } from "../services/api";
import type { AgentEvent, Investigation } from "../types/api";

/** Loads an investigation and, while it runs, streams its real backend events over SSE. */
export function useInvestigation(investigationId: string | null) {
  const [investigation, setInvestigation] = useState<Investigation | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const seen = useRef<Set<number>>(new Set());

  useEffect(() => {
    setInvestigation(null);
    setEvents([]);
    setError(null);
    seen.current = new Set();
    if (!investigationId) return;
    let unsubscribe: (() => void) | null = null;
    let cancelled = false;

    const append = (incoming: AgentEvent[]) => {
      const fresh = incoming.filter((e) => !seen.current.has(e.id));
      fresh.forEach((e) => seen.current.add(e.id));
      if (fresh.length) setEvents((prev) => [...prev, ...fresh]);
    };

    const refresh = () =>
      api.getInvestigation(investigationId).then((inv) => {
        if (cancelled) return;
        setInvestigation(inv);
        append(inv.events ?? []);
      });

    refresh()
      .then(() => {
        if (cancelled) return;
        const lastId = Math.max(0, ...Array.from(seen.current));
        unsubscribe = subscribeToEvents(
          investigationId,
          lastId,
          (event) => append([event]),
          () => void refresh(),
          () => setError("Lost the live event stream; reload to see the latest state."),
        );
      })
      .catch((err: unknown) => setError(err instanceof ApiError ? err.message : String(err)));

    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, [investigationId]);

  return { investigation, events, error };
}
