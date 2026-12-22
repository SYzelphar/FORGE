import { ChevronDown, ChevronRight, FileCode, Folder, ListChecks, MessageSquareText, RefreshCw, Search, Trash, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { CodeMap } from "../components/CodeMap";
import { CodeBlock } from "../components/CodeBlock";
import { HeatLine, type Station, type StationState } from "../components/HeatLine";
import { Button, cx, EmptyState, ErrorBanner, FileMark, SectionHeading, Skeleton } from "../components/ui";
import { usePolling } from "../hooks/usePolling";
import { countKinds, fileKind, kindBg, kindNoun, kindText, type FileKind } from "../lib/fileKind";
import { number } from "../lib/format";
import { reducedMotion } from "../lib/motion";
import { api, ApiError } from "../services/api";
import type { RepoGraph, Repository, TreeNode } from "../types/api";

/** The file the Overview is looking at; `lines` when a symbol was opened. */
export interface FileTarget {
  path: string;
  lines?: [number, number];
  /** Set when the file was opened from elsewhere: go to its code. New value, new visit. */
  visit?: number;
}

const STAGES = [
  { key: "acquiring", label: "Acquire" },
  { key: "scanning", label: "Scan" },
  { key: "parsing", label: "Parse" },
  { key: "storing", label: "Store" },
  { key: "embedding", label: "Embed" },
  { key: "indexing", label: "Index" },
];

// Language share is data, neither a state nor a kind of file, so it gets one blue ramp of its own by rank.
// The long tail is grouped as "other".
const LANGUAGE_COLOURS = ["bg-steel", "bg-temper", "bg-temper/45"];
const OTHER_COLOUR = "bg-seam-strong";

function indexingStations(repo: Repository): Station[] {
  const current = STAGES.findIndex((s) => s.key === repo.stage);
  return STAGES.map((stage, i) => {
    let state: StationState = "pending";
    if (repo.status === "ready") state = "done";
    else if (i < current) state = "done";
    else if (i === current) state = repo.status === "failed" ? "failed" : "active";
    return { ...stage, state };
  });
}

function TreeView({ node, depth, selected, onSelect }: { node: TreeNode; depth: number; selected: string | null; onSelect: (path: string) => void }) {
  const [open, setOpen] = useState(depth < 1);
  if (node.type === "file") {
    return (
      <li>
        <button
          type="button"
          onClick={() => onSelect(node.path)}
          className={cx(
            "flex w-full items-center gap-1.5 rounded py-0.5 pr-2 text-left text-[13px] transition-colors duration-150",
            selected === node.path ? "bg-iron-800 text-ash-50" : "text-ash-300 hover:bg-iron-850 hover:text-ash-100",
          )}
          style={{ paddingLeft: depth * 12 + 22 }}
        >
          <FileCode className={cx("size-3.5 shrink-0", kindText[fileKind(node.path)])} aria-hidden />
          <span className="truncate">{node.name}</span>
          {node.parse_error && <span className="ml-auto text-2xs text-straw" title={node.parse_error}>partial</span>}
        </button>
      </li>
    );
  }
  return (
    <li>
      {depth >= 0 && node.name && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="flex w-full items-center gap-1.5 rounded py-0.5 text-left text-[13px] text-ash-100 hover:bg-iron-850"
          style={{ paddingLeft: depth * 12 + 4 }}
        >
          {open ? <ChevronDown className="size-3.5 text-ash-500" aria-hidden /> : <ChevronRight className="size-3.5 text-ash-500" aria-hidden />}
          <Folder className="size-3.5 text-ash-500" aria-hidden />
          {node.name}
        </button>
      )}
      {(open || !node.name) && (
        <ul>
          {node.children?.map((child) => (
            <TreeView key={child.path} node={child} depth={node.name ? depth + 1 : depth} selected={selected} onSelect={onSelect} />
          ))}
        </ul>
      )}
    </li>
  );
}

/** Beside the map: the selected file and what it touches, or where to start when nothing is selected. */
function MapInspector({ graph, path, onPath, onAsk, onReview, onCode }: { graph: RepoGraph; path: string | null; onPath: (path: string | null) => void; onAsk: (path: string) => void; onReview: (path: string) => void; onCode: () => void }) {
  const node = path ? graph.nodes.find((n) => n.path === path) : undefined;
  const row = (target: string, detail: string) => (
    <li key={target}>
      <button type="button" onClick={() => onPath(target)} title={target} className="group flex w-full items-baseline gap-2 rounded px-2 py-1 text-left transition-colors duration-150 hover:bg-iron-750">
        <FileMark path={target} className="self-center" />
        <span className="min-w-0 truncate font-mono text-xs text-ash-100 group-hover:text-ash-50">{target.split("/").pop()}</span>
        <span className="ml-auto shrink-0 text-xs text-ash-500">{detail}</span>
      </button>
    </li>
  );
  if (!node) {
    const hubs = [...graph.nodes].filter((n) => n.used_by > 0).sort((a, b) => b.used_by - a.used_by || b.lines - a.lines).slice(0, 8);
    return (
      <div className="flex h-full flex-col p-4">
        <h2 className="text-[15px] font-semibold text-ash-50">Where to start</h2>
        <p className="mt-1 text-[13px] text-ash-300">{hubs.length ? "The files the rest of this repository leans on most." : "No resolved imports or calls between files here. Pick any file on the map."}</p>
        <ul className="-mx-2 mt-3 min-h-0 flex-1 overflow-y-auto">{hubs.map((n) => row(n.path, `used by ${n.used_by}`))}</ul>
        <p className="hidden pt-3 text-xs text-ash-500 lg:block">Hover a file to trace its dependencies. Drag to rearrange, Ctrl + scroll to zoom.</p>
      </div>
    );
  }
  const uses = graph.edges.filter((e) => e.source === node.path);
  const usedBy = graph.edges.filter((e) => e.target === node.path);
  const why = (e: { imports: number; calls: number }) => [e.imports && "imports", e.calls && `${e.calls} ${e.calls === 1 ? "call" : "calls"}`].filter(Boolean).join(", ");
  return (
    <div key={node.path} className="step-in flex h-full flex-col p-4">
      <div className="flex items-start gap-2">
        <h2 className="min-w-0 flex-1 text-[15px] font-semibold break-words text-ash-50">{node.path.split("/").pop()}</h2>
        <button type="button" onClick={() => onPath(null)} aria-label="Clear selection" className="-mt-0.5 -mr-1 rounded p-1 text-ash-500 transition-colors duration-150 hover:bg-iron-750 hover:text-ash-50"><X className="size-4" aria-hidden /></button>
      </div>
      <p className="mt-0.5 font-mono text-xs break-all text-ash-500">{node.path}</p>
      <p className="mt-2 text-[13px] text-ash-300"><FileMark path={node.path} className="mr-1.5" /><span className="capitalize">{kindNoun[fileKind(node.path)]}</span>, {number(node.lines)} {node.lines === 1 ? "line" : "lines"}, {number(node.symbols)} {node.symbols === 1 ? "symbol" : "symbols"}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="primary" icon={<MessageSquareText className="size-3.5" aria-hidden />} onClick={() => onAsk(node.path)}>Ask</Button>
        <Button icon={<ListChecks className="size-3.5" aria-hidden />} onClick={() => onReview(node.path)}>Review</Button>
        <Button icon={<FileCode className="size-3.5" aria-hidden />} onClick={onCode}>Code</Button>
      </div>
      <div className="-mx-2 mt-4 min-h-0 flex-1 overflow-y-auto">
        {([["Used by", usedBy.map((e) => [e.source, why(e)])], ["Uses", uses.map((e) => [e.target, why(e)])]] as [string, [string, string][]][]).map(([title, rows]) => (
          <div key={title} className="mb-3">
            <h3 className="flex items-center gap-1.5 px-2 pb-1 text-xs font-semibold text-ash-300">
              {title} <span className="font-normal text-ash-500">{rows.length}</span>
              {/* Who leans on this file: mostly tests, or the code itself? */}
              {rows.length > 1 && (
                <span className="ml-auto flex gap-2.5 font-normal text-ash-500">
                  {countKinds(rows.map(([target]) => target)).map((k) => <span key={k.kind} className="flex items-center gap-1"><span className={cx("size-2 rounded-[2px]", kindBg[k.kind])} aria-hidden />{k.count} {k.count === 1 ? k.kind : k.label.toLowerCase()}</span>)}
                </span>
              )}
            </h3>
            {rows.length ? <ul>{rows.map(([target, detail]) => row(target, detail))}</ul> : <p className="px-2 text-xs text-ash-500">No files in this repository.</p>}
          </div>
        ))}
      </div>
    </div>
  );
}

// Maps that already played their opening this session.
const opened = new Set<string>();

function RepositoryMap({ repoId, graph, error, path, onPath, onAsk, onReview, onCode }: { repoId: string; graph: RepoGraph | null; error: string | null; path: string | null; onPath: (path: string | null) => void; onAsk: (path: string) => void; onReview: (path: string) => void; onCode: () => void }) {
  const [filter, setFilter] = useState("");
  const [only, setOnly] = useState<FileKind | null>(null);
  const intro = !!graph && !opened.has(repoId);
  useEffect(() => {
    if (graph) opened.add(repoId);
  }, [graph, repoId]);
  if (error) return <div className="px-6 pt-6"><ErrorBanner title="The code map could not load" message={error} /></div>;
  const q = filter.trim().toLowerCase();
  const hits = q && graph ? graph.nodes.filter((n) => n.path.toLowerCase().includes(q)) : [];
  return (
    <section aria-label="Code map" className="flex flex-col border-b border-seam lg:h-[clamp(27rem,calc(100vh-12.5rem),52rem)] lg:flex-row">
      <div className="relative h-[24rem] min-w-0 shrink-0 lg:h-auto lg:flex-1 lg:shrink">
        {graph ? <CodeMap key={repoId} graph={graph} label="Code map" selected={path} onSelect={onPath} onOpen={onCode} filter={filter} only={only} intro={intro} className="h-full" /> : <Skeleton className="h-full rounded-none" />}
        <div className="absolute top-3 left-3 flex h-8 w-56 items-center gap-2 rounded-md border border-seam-strong bg-iron-950 px-2.5 transition-colors duration-150 focus-within:border-steel">
          <Search className="size-3.5 shrink-0 text-ash-500" aria-hidden />
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && hits.length) onPath(hits.sort((a, b) => b.used_by - a.used_by)[0].path);
              if (e.key === "Escape") setFilter("");
            }}
            aria-label="Find a file on the map"
            placeholder="Find a file"
            spellCheck={false}
            className="w-full bg-transparent text-[13px] text-ash-100 outline-none"
          />
          {q && <span className="shrink-0 font-mono text-xs text-ash-500">{hits.length}</span>}
        </div>
        {/* The key to the colours, and a way to look at one kind alone. */}
        {graph && (
          <div role="group" aria-label="Show one kind of file" className="absolute right-3 bottom-13 left-3 flex flex-wrap gap-1 sm:bottom-3 sm:left-auto">
            {countKinds(graph.nodes.map((n) => n.path)).map((k) => (
              <button
                key={k.kind}
                type="button"
                aria-pressed={only === k.kind}
                onClick={() => setOnly(only === k.kind ? null : k.kind)}
                title={only === k.kind ? "Show every file" : `Show only ${k.label.toLowerCase()}`}
                className={cx(
                  "flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs transition duration-150 active:scale-[0.97]",
                  only === k.kind ? "border-ash-300 bg-iron-750 text-ash-50" : "border-transparent bg-iron-900/80 text-ash-300 hover:bg-iron-800 hover:text-ash-50",
                  only && only !== k.kind && "opacity-60",
                )}
              >
                <span className={cx("size-2.5 rounded-[3px]", kindBg[k.kind])} aria-hidden />
                {k.label}
                <span className="font-mono text-ash-500">{k.count}</span>
              </button>
            ))}
          </div>
        )}
        {graph && graph.total_files > graph.nodes.length && (
          <p className="absolute top-3 right-3 rounded-md bg-iron-850 px-2 py-1 text-xs text-ash-300">Showing the {number(graph.nodes.length)} most connected of {number(graph.total_files)} files</p>
        )}
      </div>
      <div className="max-h-[26rem] shrink-0 border-t border-seam bg-iron-850 lg:max-h-none lg:w-[19rem] lg:border-t-0 lg:border-l">
        {graph ? <MapInspector graph={graph} path={path} onPath={onPath} onAsk={onAsk} onReview={onReview} onCode={onCode} /> : <div className="space-y-3 p-4"><Skeleton className="h-5 w-32" /><Skeleton className="h-24" /></div>}
      </div>
    </section>
  );
}

function FileBrowser({ repoId, target, onTarget }: { repoId: string; target: FileTarget | null; onTarget: (target: FileTarget) => void }) {
  const tree = usePolling(() => api.tree(repoId), null, [repoId]);
  const path = target?.path ?? null;
  const file = usePolling(() => (path ? api.file(repoId, path) : Promise.resolve(null)), null, [repoId, path]);
  const highlight = target?.lines ?? null;

  return (
    <div className="grid min-h-[28rem] gap-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <div className="max-h-[36rem] overflow-y-auto rounded-md border border-seam bg-iron-850 p-2">
        {tree.loading && <Skeleton className="h-40" />}
        {tree.error && <p className="p-2 text-xs text-crack">{tree.error}</p>}
        {tree.data && (
          <ul>
            <TreeView node={tree.data} depth={0} selected={path} onSelect={(p) => onTarget({ path: p })} />
          </ul>
        )}
      </div>
      <div className="min-w-0">
        {!path && <EmptyState title="Select a file">Browse exactly what FORGE indexed: files, the symbols Tree-sitter extracted, and resolved imports.</EmptyState>}
        {path && file.loading && <Skeleton className="h-64" />}
        {path && file.error && <ErrorBanner message={file.error} />}
        {file.data && (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
              <h4 className="flex items-center gap-2 font-mono text-[13px] text-ash-50"><FileMark path={file.data.path} />{file.data.path}</h4>
              <span className="text-xs text-ash-500">
                {file.data.language} · {number(file.data.line_count)} lines · {file.data.symbols.length} symbols
                {file.data.parse_error ? ` · ${file.data.parse_error}` : ""}
              </span>
            </div>
            {file.data.symbols.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {file.data.symbols.slice(0, 60).map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => onTarget({ path: file.data!.path, lines: [s.start_line, s.end_line] })}
                    className="rounded border border-seam-strong px-1.5 py-0.5 font-mono text-2xs text-ash-300 hover:border-steel hover:text-ash-50"
                    title={s.signature ?? undefined}
                  >
                    {s.qualified_name} <span className="text-ash-500">L{s.start_line}</span>
                  </button>
                ))}
              </div>
            )}
            {(file.data.imports.length > 0 || file.data.imported_by.length > 0) && (
              <div className="grid gap-3 text-xs sm:grid-cols-2">
                <div>
                  <p className="mb-1 font-semibold text-ash-300">Imports</p>
                  <ul className="space-y-0.5 font-mono text-ash-500">
                    {file.data.imports.slice(0, 12).map((imp, i) => (
                      <li key={i} className="truncate">
                        L{imp.line} {imp.module || ".".repeat(imp.level)}
                        {imp.resolved_path && <span className="text-steel"> → {imp.resolved_path}</span>}
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <p className="mb-1 font-semibold text-ash-300">Imported by</p>
                  <ul className="space-y-0.5 font-mono text-ash-500">
                    {file.data.imported_by.length === 0 && <li>no files in this repository</li>}
                    {file.data.imported_by.slice(0, 12).map((imp, i) => (
                      <li key={i} className="truncate">{imp.path}:{imp.line}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
            <CodeBlock content={file.data.content} startLine={1} highlight={highlight} path={file.data.path} className="max-h-[32rem] overflow-y-auto" />
          </div>
        )}
      </div>
    </div>
  );
}

export function OverviewView({ repo, graph, graphError, target, onTarget, onAsk, onReview, onReindexed, onDeleted }: {
  repo: Repository;
  graph: RepoGraph | null;
  graphError: string | null;
  target: FileTarget | null;
  onTarget: (target: FileTarget | null) => void;
  onAsk: (path: string) => void;
  onReview: (path: string) => void;
  onReindexed: () => void;
  onDeleted: () => void;
}) {
  const files = useRef<HTMLDivElement>(null);
  const showCode = () => files.current?.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
  // Opened at a symbol from the palette: go to its code. Picking symbols in the browser never moves the page.
  useEffect(() => {
    if (target?.visit && target.lines) showCode();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target?.visit]);
  const [busy, setBusy] = useState<"reindex" | "delete" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const stats = repo.stats;
  const inProgress = repo.status === "pending" || repo.status === "indexing";

  const act = async (kind: "reindex" | "delete") => {
    setBusy(kind);
    setError(null);
    try {
      if (kind === "reindex") {
        await api.reindex(repo.id);
        onReindexed();
      } else {
        await api.deleteRepository(repo.id);
        onDeleted();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const allLanguages = Object.entries(stats.languages ?? {}).sort((a, b) => b[1] - a[1]);
  const totalFiles = allLanguages.reduce((sum, [, n]) => sum + n, 0) || 1;
  const tail = allLanguages.slice(LANGUAGE_COLOURS.length);
  const languages: [string, number, string][] = [
    ...allLanguages.slice(0, LANGUAGE_COLOURS.length).map(([lang, n], i): [string, number, string] => [lang, n, LANGUAGE_COLOURS[i]]),
    ...(tail.length ? [[`other (${tail.map(([l]) => l).join(", ")})`, tail.reduce((sum, [, n]) => sum + n, 0), OTHER_COLOUR] as [string, number, string]] : []),
  ];

  return (
    <>
    {repo.status === "ready" && (
      <RepositoryMap repoId={repo.id} graph={graph} error={graphError} path={target?.path ?? null} onPath={(p) => onTarget(p ? { path: p } : null)} onAsk={onAsk} onReview={onReview} onCode={showCode} />
    )}
    <div className="px-6 py-6">
      {(inProgress || repo.status === "failed") && (
        <section className="mb-8 max-w-3xl rounded-lg border border-seam bg-iron-850 p-5">
          <div className="mb-5 flex items-baseline justify-between gap-3">
            <h2 className="text-[15px] font-semibold text-ash-50">{repo.status === "failed" ? "Indexing failed" : "Indexing"}</h2>
            {inProgress && <span className="font-mono text-xs text-forge">{Math.round(repo.progress * 100)}%</span>}
          </div>
          <HeatLine stations={indexingStations(repo)} ariaLabel="Indexing progress" live={repo.status === "pending" || repo.status === "indexing"} />
          <p className="mt-4 text-[13px] text-ash-300">{repo.message}</p>
          {repo.error && (
            <div className="mt-3">
              <ErrorBanner message={repo.error}>
                {stats.failure_details && <pre className="mt-2 overflow-x-auto font-mono text-2xs text-ash-300">{JSON.stringify(stats.failure_details, null, 2)}</pre>}
              </ErrorBanner>
            </div>
          )}
        </section>
      )}

      {error && <div className="mb-4"><ErrorBanner message={error} /></div>}

      {repo.status === "ready" && (
        <>
          <div ref={files} className="scroll-mt-5">
            <SectionHeading>Files</SectionHeading>
            <FileBrowser repoId={repo.id} target={target} onTarget={onTarget} />
          </div>
          <details className="group mt-8 border-t border-seam pt-4">
            <summary className="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded text-[15px] font-semibold text-ash-50 select-none">
              <ChevronRight className="size-4 text-ash-500 transition-transform duration-200 group-open:rotate-90" aria-hidden />
              Index details
            </summary>
          <div className="mt-4 grid gap-8 xl:grid-cols-[minmax(0,1fr)_22rem]">
            <section>
              <dl className="grid grid-cols-2 gap-x-8 gap-y-1.5 text-[13px] sm:grid-cols-3">
                {[
                  ["Files indexed", stats.files_indexed],
                  ["Parsed with Tree-sitter", stats.files_parsed],
                  ["Syntax errors (partially parsed)", stats.files_with_syntax_errors],
                  ["Symbols", stats.symbols],
                  ["Chunks", stats.chunks],
                  ["Lines", stats.total_lines],
                  ["Imports resolved", stats.imports != null ? `${number(stats.resolved_imports)} of ${number(stats.imports)}` : undefined],
                  ["Calls resolved", stats.calls != null ? `${number(stats.resolved_calls)} of ${number(stats.calls)}` : undefined],
                  ["Embedding model", stats.embedding_model],
                ].map(([label, value]) => (
                  <div key={label as string} className="flex flex-col border-b border-seam py-1.5">
                    <dt className="text-xs text-ash-500">{label}</dt>
                    <dd className="font-mono text-ash-100">{typeof value === "number" ? number(value) : value ?? "—"}</dd>
                  </div>
                ))}
              </dl>

              <SectionHeading>Languages</SectionHeading>
              <div className="flex h-2.5 gap-px overflow-hidden rounded-sm" role="img" aria-label="Files by language">
                {languages.map(([lang, count, colour]) => (
                  <span key={lang} className={colour} style={{ width: `${(count / totalFiles) * 100}%` }} />
                ))}
              </div>
              <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ash-300">
                {languages.map(([lang, count, colour]) => (
                  <li key={lang} className="flex items-center gap-1.5">
                    <span className={cx("size-2 rounded-sm", colour)} />
                    {lang} <span className="font-mono text-ash-500">{count}</span>
                  </li>
                ))}
              </ul>
            </section>

            <section>
              <SectionHeading>Skipped while scanning</SectionHeading>
              <table className="w-full text-[13px]">
                <tbody>
                  {Object.entries(stats.skipped ?? {}).map(([reason, count]) => (
                    <tr key={reason} className="border-b border-seam">
                      <td className="py-1 text-ash-300">{reason.replace(/_/g, " ")}</td>
                      <td className="py-1 text-right font-mono text-ash-100">{number(count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <SectionHeading>Indexing time</SectionHeading>
              <table className="w-full text-[13px]">
                <tbody>
                  {Object.entries(stats.timings ?? {}).map(([step, seconds]) => (
                    <tr key={step} className="border-b border-seam">
                      <td className="py-1 text-ash-300">{step.replace(/_s$/, "").replace(/_/g, " ")}</td>
                      <td className="py-1 text-right font-mono text-ash-100">{seconds.toFixed(2)} s</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </div>
          </details>
        </>
      )}

      <div className="mt-10 flex flex-wrap items-center gap-3 border-t border-seam pt-5">
        <Button icon={<RefreshCw className="size-3.5" aria-hidden />} onClick={() => act("reindex")} busy={busy === "reindex"} disabled={inProgress}>
          Re-index
        </Button>
        <div className="ml-auto flex items-center gap-2">
          {confirmDelete ? (
            <>
              <span className="text-xs text-ash-300">Delete {repo.name}, its index and history?</span>
              <Button variant="ghost" onClick={() => setConfirmDelete(false)}>Keep</Button>
              <Button variant="danger" icon={<Trash className="size-3.5" aria-hidden />} onClick={() => act("delete")} busy={busy === "delete"}>
                Delete permanently
              </Button>
            </>
          ) : (
            <Button variant="danger" icon={<Trash className="size-3.5" aria-hidden />} onClick={() => setConfirmDelete(true)} disabled={inProgress}>
              Delete repository
            </Button>
          )}
        </div>
      </div>
    </div>
    </>
  );
}
