import { useEffect, useState } from "react";
import { api, ApiError } from "../services/api";
import type { RepoGraph, Repository } from "../types/api";

// One request per indexed version of a repository; Overview, runs and the palette share it.
const cache = new Map<string, Promise<RepoGraph>>();

export function useGraph(repo: Repository | undefined): { graph: RepoGraph | null; error: string | null } {
  const [state, setState] = useState<{ key: string; graph: RepoGraph | null; error: string | null }>({ key: "", graph: null, error: null });
  const key = repo?.status === "ready" ? `${repo.id}@${repo.indexed_at}` : "";
  const id = repo?.id;
  useEffect(() => {
    if (!key || !id) return;
    let current = true;
    const load = cache.get(key) ?? api.graph(id);
    cache.set(key, load);
    load.then(
      (graph) => current && setState({ key, graph, error: null }),
      (err: unknown) => {
        cache.delete(key);
        if (current) setState({ key, graph: null, error: err instanceof ApiError ? err.message : String(err) });
      },
    );
    return () => {
      current = false;
    };
  }, [key, id]);
  return state.key === key ? state : { graph: null, error: null };
}
