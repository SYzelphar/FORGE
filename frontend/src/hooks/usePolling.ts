import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../services/api";

/**
 * Fetch `load` now and then every `intervalMs` (when intervalMs is null, only on demand via `reload`).
 * Keeps the last good data while a refresh is in flight so the UI never flashes empty.
 */
export function usePolling<T>(load: () => Promise<T>, intervalMs: number | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;

  const reload = useCallback(async () => {
    try {
      const result = await loadRef.current();
      setData(result);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    setData(null);
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    if (intervalMs == null) return;
    const timer = window.setInterval(() => void reload(), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs, reload]);

  return { data, error, loading, reload, setData };
}
