import { Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { CodeBlock } from "../components/CodeBlock";
import { Button, cx, EmptyState, ErrorBanner, Field, FileMark, inputClass, Skeleton } from "../components/ui";
import { lineRange } from "../lib/format";
import { api, ApiError } from "../services/api";
import type { RetrievalMode, SearchHit, SearchResponse } from "../types/api";

const MODES: { id: RetrievalMode; label: string; note: string }[] = [
  { id: "auto", label: "Auto", note: "hybrid + rerank for exact terms, semantic for prose (FORGE's default)" },
  { id: "semantic", label: "Semantic", note: "bge-small embeddings, FAISS cosine" },
  { id: "keyword", label: "Keyword", note: "BM25 over code-aware tokens" },
  { id: "hybrid", label: "Hybrid", note: "Reciprocal Rank Fusion of both" },
  { id: "hybrid_rerank", label: "Hybrid + rerank", note: "RRF, then bge-reranker cross-encoder" },
];

function Score({ label, value, rank }: { label: string; value: number | null; rank?: number | null }) {
  if (value == null) return <span className="text-ash-500">{label} —</span>;
  return (
    <span>
      {label} <span className="text-ash-100">{value.toFixed(3)}</span>
      {rank != null && <span className="text-ash-500"> #{rank}</span>}
    </span>
  );
}

function HitRow({ hit, rank }: { hit: SearchHit; rank: number }) {
  const [open, setOpen] = useState(rank <= 2);
  return (
    <li className="rounded-md border border-seam bg-iron-850">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2 text-left">
        <span className="font-mono text-xs text-ash-500">{rank}</span>
        <FileMark path={hit.path} className="-mr-1 self-center" />
        <span className="font-mono text-[13px] text-ash-50">{hit.path}:{lineRange(hit.start_line, hit.end_line)}</span>
        {hit.symbol && <span className="font-mono text-xs text-steel">{hit.symbol}</span>}
        <span className="text-2xs text-ash-500 uppercase">{hit.symbol_kind ?? hit.chunk_type}</span>
        <span className="ml-auto font-mono text-xs text-ash-100">{hit.score_type} {hit.score.toFixed(3)}</span>
      </button>
      <div className="flex flex-wrap gap-x-4 px-3 pb-2 font-mono text-2xs text-ash-500">
        <Score label="cosine" value={hit.semantic_score} rank={hit.semantic_rank} />
        <Score label="bm25" value={hit.bm25_score} rank={hit.bm25_rank} />
        <Score label="rrf" value={hit.rrf_score} />
        <Score label="rerank" value={hit.rerank_score} />
        <span>found by {hit.retrievers.join(" + ") || "—"}</span>
      </div>
      {open && <div className="px-3 pb-3"><CodeBlock content={hit.content} startLine={hit.start_line} path={hit.path} maxLines={30} /></div>}
    </li>
  );
}

export function SearchView({ repoId }: { repoId: string }) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("auto");
  const [topK, setTopK] = useState(8);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<SearchResponse | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResponse(await api.search(repoId, query, mode, topK));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl px-6 py-6">
      <form onSubmit={submit} className="flex flex-col gap-3 rounded-lg border border-seam bg-iron-850 p-5">
        <div className="flex items-center gap-2 text-ash-50">
          <Search className="size-4" aria-hidden />
          <h2 className="text-[15px] font-semibold">Retrieval playground</h2>
        </div>
        <p className="max-w-prose text-[13px] text-ash-300">The exact retrieval the agent uses, without the LLM. Compare modes on the same query to see what each stage contributes.</p>
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_12rem_6rem]">
          <Field label="Query" htmlFor="search-query">
            <input id="search-query" spellCheck={false} value={query} onChange={(e) => setQuery(e.target.value)} className={inputClass} placeholder="where are redirects followed" />
          </Field>
          <Field label="Mode" htmlFor="search-mode">
            <select id="search-mode" value={mode} onChange={(e) => setMode(e.target.value as RetrievalMode)} className={inputClass}>
              {MODES.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
            </select>
          </Field>
          <Field label="Results" htmlFor="search-k">
            <input id="search-k" type="number" min={1} max={30} value={topK} onChange={(e) => setTopK(Math.min(30, Math.max(1, Number(e.target.value) || 1)))} className={inputClass} />
          </Field>
        </div>
        <p className="text-xs text-ash-500">{MODES.find((m) => m.id === mode)?.note}. Reranking runs on CPU and can take several seconds.</p>
        <Button type="submit" variant="primary" busy={busy} disabled={query.trim().length < 2} className="self-start">Search</Button>
      </form>

      {error && <div className="mt-4"><ErrorBanner message={error} /></div>}
      {busy && !response && <div className="mt-4 space-y-2"><Skeleton className="h-16" /><Skeleton className="h-16" /></div>}

      {response && (
        <section className={cx("mt-6", busy && "opacity-60")} aria-busy={busy}>
          <div className="mb-3 flex flex-wrap items-baseline gap-x-5 gap-y-1 text-xs text-ash-500">
            <span>mode <span className="font-mono text-ash-100">{response.mode}{response.mode !== response.resolved_mode ? ` → ${response.resolved_mode}` : ""}</span></span>
            {response.identifiers.length > 0 && <span>identifiers <span className="font-mono text-steel">{response.identifiers.join(", ")}</span></span>}
            <span>{response.candidates_considered} candidates after dedup</span>
            <span className="font-mono">
              {Object.entries(response.timings_ms).map(([k, v]) => `${k} ${v.toFixed(1)}ms`).join(" · ")}
            </span>
          </div>
          {response.results.length === 0 ? (
            <EmptyState title="No results">Nothing in the index matched. Try different wording, or the keyword mode for exact identifiers.</EmptyState>
          ) : (
            <ol className="space-y-2">{response.results.map((hit, i) => <HitRow key={hit.chunk_id} hit={hit} rank={i + 1} />)}</ol>
          )}
        </section>
      )}
    </div>
  );
}
