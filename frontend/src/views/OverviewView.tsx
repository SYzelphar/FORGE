import { ChevronDown, ChevronRight, FileCode, Folder, RefreshCw, Trash } from "lucide-react";
import { useState } from "react";
import { CodeBlock } from "../components/CodeBlock";
import { HeatLine, type Station, type StationState } from "../components/HeatLine";
import { Button, cx, EmptyState, ErrorBanner, SectionHeading, Skeleton } from "../components/ui";
import { usePolling } from "../hooks/usePolling";
import { number } from "../lib/format";
import { api, ApiError } from "../services/api";
import type { Repository, TreeNode } from "../types/api";

const STAGES = [
  { key: "acquiring", label: "Acquire" },
  { key: "scanning", label: "Scan" },
  { key: "parsing", label: "Parse" },
  { key: "storing", label: "Store" },
  { key: "embedding", label: "Embed" },
  { key: "indexing", label: "Index" },
];

// Neutral ramp: language share is data, not state, so it never borrows the tempering colours (Heat Rule).
// The top languages get their own shade; the long tail is grouped as "other".
const LANGUAGE_COLOURS = ["bg-ash-100", "bg-ash-300", "bg-ash-500"];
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
          <FileCode className={cx("size-3.5 shrink-0", node.parsed ? "text-steel" : "text-ash-500")} aria-hidden />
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

function FileBrowser({ repoId }: { repoId: string }) {
  const tree = usePolling(() => api.tree(repoId), null, [repoId]);
  const [path, setPath] = useState<string | null>(null);
  const file = usePolling(() => (path ? api.file(repoId, path) : Promise.resolve(null)), null, [repoId, path]);
  const [highlight, setHighlight] = useState<[number, number] | null>(null);

  return (
    <div className="grid min-h-[28rem] gap-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <div className="max-h-[36rem] overflow-y-auto rounded-md border border-seam bg-iron-850 p-2">
        {tree.loading && <Skeleton className="h-40" />}
        {tree.error && <p className="p-2 text-xs text-crack">{tree.error}</p>}
        {tree.data && (
          <ul>
            <TreeView node={tree.data} depth={0} selected={path} onSelect={(p) => { setPath(p); setHighlight(null); }} />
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
              <h4 className="font-mono text-[13px] text-ash-50">{file.data.path}</h4>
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
                    onClick={() => setHighlight([s.start_line, s.end_line])}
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
            <CodeBlock content={file.data.content} startLine={1} highlight={highlight} className="max-h-[32rem] overflow-y-auto" />
          </div>
        )}
      </div>
    </div>
  );
}

export function OverviewView({ repo, onReindexed, onDeleted }: { repo: Repository; onReindexed: () => void; onDeleted: () => void }) {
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
          <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_22rem]">
            <section>
              <SectionHeading>Index</SectionHeading>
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

          <SectionHeading>Files</SectionHeading>
          <FileBrowser repoId={repo.id} />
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
  );
}
