import { GitBranch, Plus, Search, Settings, Upload } from "lucide-react";
import { relativeTime, repoTemper } from "../lib/format";
import type { Repository } from "../types/api";
import { cx, Skeleton, StateDot } from "./ui";

const BANDS: [string, number, number][] = [["forge", 0, 5], ["straw", 5, 5.5], ["bronze", 10.5, 5.5], ["violet", 16, 5], ["temper", 21, 5]];

/** A short steel bar in its temper colours. While FORGE is indexing or investigating, heat runs along it. */
export function ForgeMark({ className, working = false }: { className?: string; working?: boolean }) {
  return (
    <svg viewBox="0 0 26 10" className={cx(className, working && "mark-working")} role={working ? "img" : undefined} aria-label={working ? "FORGE is working" : undefined} aria-hidden={working ? undefined : true}>
      {BANDS.map(([colour, x, width], i) => (
        <rect key={colour} x={x} y="0" width={width} height="10" fill={`var(--color-${colour})`} style={{ animationDelay: `${i * 130}ms` }} />
      ))}
    </svg>
  );
}

export function Sidebar({
  repositories,
  loading,
  selectedId,
  view,
  working = false,
  onSearch,
  onSelect,
  onNew,
  onSettings,
}: {
  repositories: Repository[] | null;
  loading: boolean;
  selectedId: string | null;
  view: string;
  working?: boolean;
  onSearch: () => void;
  onSelect: (id: string) => void;
  onNew: () => void;
  onSettings: () => void;
}) {
  return (
    <nav aria-label="Repositories" className="flex h-full w-full flex-col bg-iron-950">
      <div className="flex h-14 items-center gap-2.5 border-b border-seam px-4">
        <ForgeMark className="h-2.5 w-7" working={working} />
        <span className="text-[15px] font-bold tracking-[0.18em] text-ash-50">FORGE</span>
      </div>

      <div className="flex flex-col gap-1.5 px-3 pt-3">
        <button type="button" onClick={onSearch} className="flex h-8 w-full items-center gap-2 rounded-md bg-iron-850 px-3 text-[13px] text-ash-300 transition duration-150 hover:bg-iron-800 hover:text-ash-50 active:scale-[0.98]">
          <Search className="size-3.5" aria-hidden />
          Search or jump to
          <kbd className="ml-auto font-mono text-2xs text-ash-500">Ctrl K</kbd>
        </button>
        <button
          type="button"
          onClick={onNew}
          className={cx(
            "flex h-8 w-full items-center gap-2 rounded-md border px-3 text-[13px] transition-colors duration-150",
            view === "new" ? "border-steel bg-iron-800 text-ash-50" : "border-seam-strong text-ash-100 hover:border-ash-500 hover:bg-iron-850",
          )}
        >
          <Plus className="size-3.5" aria-hidden />
          New repository
        </button>
      </div>

      <h2 className="px-4 pt-5 pb-1.5 text-2xs font-semibold tracking-wide text-ash-500 uppercase">Repositories</h2>
      <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {loading && !repositories && [0, 1, 2].map((i) => <Skeleton key={i} className="mx-2 my-2 h-9" />)}
        {repositories?.length === 0 && <li className="px-2 py-2 text-xs text-ash-500">No repositories yet.</li>}
        {repositories?.map((repo) => {
          const active = view === "repo" && repo.id === selectedId;
          return (
            <li key={repo.id}>
              <button
                type="button"
                onClick={() => onSelect(repo.id)}
                aria-current={active ? "page" : undefined}
                className={cx(
                  "group flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left transition-colors duration-150",
                  active ? "bg-iron-800" : "hover:bg-iron-850",
                )}
              >
                <StateDot state={repoTemper(repo.status)} label={repo.status === "ready" ? "indexed" : repo.status} />
                <span className="min-w-0 flex-1">
                  <span className={cx("block truncate text-[13px]", active ? "font-semibold text-ash-50" : "text-ash-100")}>{repo.name}</span>
                  <span className="flex items-center gap-1 text-2xs text-ash-500">
                    {repo.source_type === "git" ? <GitBranch className="size-3" aria-hidden /> : <Upload className="size-3" aria-hidden />}
                    {repo.status === "indexing" || repo.status === "pending" ? (
                      <span className="text-forge">{repo.stage ?? "queued"} · {Math.round(repo.progress * 100)}%</span>
                    ) : repo.status === "failed" ? (
                      <span className="text-crack">indexing failed</span>
                    ) : (
                      <span>{relativeTime(repo.indexed_at)}</span>
                    )}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      <div className="border-t border-seam p-2">
        <button
          type="button"
          onClick={onSettings}
          className={cx(
            "flex h-8 w-full items-center gap-2 rounded-md px-2 text-[13px] transition-colors duration-150",
            view === "settings" ? "bg-iron-800 text-ash-50" : "text-ash-300 hover:bg-iron-850 hover:text-ash-50",
          )}
        >
          <Settings className="size-3.5" aria-hidden />
          System status
        </button>
      </div>
    </nav>
  );
}
