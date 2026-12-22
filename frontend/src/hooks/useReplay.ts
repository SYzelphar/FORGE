import { useCallback, useEffect, useState } from "react";

export interface Replay {
  /** Steps shown so far. */
  count: number;
  total: number;
  playing: boolean;
  /** Looking at an earlier point than the end. */
  rewound: boolean;
  toggle: () => void;
  start: () => void;
  seek: (count: number) => void;
}

const STEP_MS = 850;

/** Steps through a finished run's trace. A live run always shows its newest step. */
export function useReplay(runId: string | null, total: number, live: boolean): Replay {
  // null: at the end, following new steps as they arrive.
  const [at, setAt] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    setAt(null);
    setPlaying(false);
  }, [runId, live]);

  const count = at === null ? total : Math.min(at, total);
  useEffect(() => {
    if (!playing) return;
    if (count >= total) {
      setAt(null);
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => setAt(count + 1), STEP_MS);
    return () => window.clearTimeout(timer);
  }, [playing, count, total]);

  const start = useCallback(() => {
    setAt(1);
    setPlaying(true);
  }, []);
  const toggle = useCallback(() => {
    if (playing) setPlaying(false);
    else if (count >= total) start();
    else setPlaying(true);
  }, [playing, count, total, start]);
  const seek = useCallback((n: number) => {
    setPlaying(false);
    setAt(n >= total ? null : Math.max(1, n));
  }, [total]);

  return { count, total, playing, rewound: at !== null && at < total, toggle, start, seek };
}
