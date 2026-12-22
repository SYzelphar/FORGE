import { Bug, ClockArrowLeft, FlaskConical, LayoutDashboard, ListChecks, MessageSquareText, Search } from "lucide-react";
import type { KeyboardEvent } from "react";
import { number, repoTemper } from "../lib/format";
import type { Repository } from "../types/api";
import { cx, StateDot, temperText } from "./ui";

export type Tab = "overview" | "ask" | "debug" | "review" | "tests" | "search" | "history";

export const TABS: { id: Tab; label: string; icon: typeof Bug }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "ask", label: "Ask", icon: MessageSquareText },
  { id: "debug", label: "Debug", icon: Bug },
  { id: "review", label: "Review", icon: ListChecks },
  { id: "tests", label: "Tests", icon: FlaskConical },
  { id: "search", label: "Search", icon: Search },
  { id: "history", label: "History", icon: ClockArrowLeft },
];

function onTabKey(e: KeyboardEvent<HTMLDivElement>, tab: Tab, onTab: (tab: Tab) => void) {
  const at = TABS.findIndex((t) => t.id === tab);
  const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: TABS.length - 1 }[e.key];
  if (to === undefined) return;
  e.preventDefault();
  const next = TABS[(to + TABS.length) % TABS.length].id;
  onTab(next);
  document.getElementById(`tab-${next}`)?.focus();
}

export function RepoHeader({ repo, tab, onTab }: { repo: Repository; tab: Tab; onTab: (tab: Tab) => void }) {
  const stats = repo.stats;
  const state = repoTemper(repo.status);
  return (
    <header className="border-b border-seam bg-iron-900">
      <div className="flex min-h-14 flex-wrap items-center gap-x-6 gap-y-1 px-5 py-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <StateDot state={state} />
          <h1 className="truncate text-base font-semibold text-ash-50">{repo.name}</h1>
          <span className={cx("text-xs font-semibold", temperText[state])}>{repo.status === "ready" ? "indexed" : repo.status}</span>
        </div>
        {repo.status === "ready" && (
          <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-1 font-mono text-xs text-ash-300">
            {[
              ["files", stats.files_indexed],
              ["symbols", stats.symbols],
              ["chunks", stats.chunks],
              ["lines", stats.total_lines],
            ].map(([label, value]) => (
              <div key={label as string} className="flex items-baseline gap-1.5">
                <dd className="text-ash-100">{number(value as number)}</dd>
                <dt className="text-ash-500">{label}</dt>
              </div>
            ))}
          </dl>
        )}
        <span className="ml-auto truncate font-mono text-xs text-ash-500" title={repo.source_ref}>
          {repo.source_ref}
        </span>
      </div>
      <div role="tablist" aria-label="Workspace" onKeyDown={(e) => onTabKey(e, tab, onTab)} className="flex gap-1 overflow-x-auto overflow-y-hidden px-3">
        {TABS.map(({ id, label, icon: Icon }, i) => {
          const selected = id === tab;
          return (
            <button
              key={id}
              id={`tab-${id}`}
              tabIndex={selected ? 0 : -1}
              title={`${label} (Alt+${i + 1})`}
              role="tab"
              type="button"
              aria-selected={selected}
              onClick={() => onTab(id)}
              className={cx(
                "relative flex h-9 shrink-0 items-center gap-1.5 px-3 text-[13px] -outline-offset-2 transition-colors duration-150",
                selected ? "text-ash-50" : "text-ash-500 hover:text-ash-100",
              )}
            >
              <Icon className={cx("size-3.5", selected && "text-temper")} aria-hidden />
              {label}
              {selected && <span aria-hidden className="tab-line absolute inset-x-2 bottom-0 h-0.5 bg-temper" />}
            </button>
          );
        })}
      </div>
    </header>
  );
}
