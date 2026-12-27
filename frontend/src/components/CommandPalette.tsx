// Ctrl+K: every screen, repository, file, symbol and past run, from the keyboard. The native dialog
// gives the focus trap, Escape and focus return.
import { ClockArrowLeft, CornerDownLeft, FileCode, FolderGit2, Plus, Search, Settings, SquareFunction } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { fileKind, kindText } from "../lib/fileKind";
import { relativeTime, taskLabel } from "../lib/format";
import { api } from "../services/api";
import type { Investigation, RepoGraph, Repository, SymbolInfo } from "../types/api";
import { TABS, type Tab } from "./RepoHeader";
import { cx } from "./ui";

interface Item {
  id: string;
  group: string;
  title: string;
  detail?: string;
  keys?: string;
  icon: ReactNode;
  mono?: boolean;
  /** Other words people type for this. */
  also?: string;
  run: () => void;
}

const TAB_WORDS: Record<Tab, string> = {
  overview: "map code graph files home", ask: "question chat explain", debug: "bug error stack trace fix",
  review: "check lint problems", tests: "pytest unit generate sandbox", search: "find retrieval grep", history: "past runs previous",
};

/** Letters in order, rewarding word starts and unbroken runs; -1 when they are not all there. */
export function fuzzy(query: string, text: string): number {
  const q = query.toLowerCase().replace(/\s+/g, "");
  const t = text.toLowerCase();
  if (!q) return 0;
  const whole = t.indexOf(q);
  if (whole >= 0) return 100 - Math.min(40, whole) + (whole === 0 || /[\s/._-]/.test(t[whole - 1]) ? 30 : 0) - t.length * 0.05;
  let score = 0, from = 0, last = -2;
  for (const ch of q) {
    const at = t.indexOf(ch, from);
    if (at < 0) return -1;
    score += at === last + 1 ? 4 : at === 0 || /[\s/._-]/.test(t[at - 1]) ? 3 : 0.5;
    last = at;
    from = at + 1;
  }
  return score - (last - q.length) * 0.15 - t.length * 0.02;
}

export function CommandPalette({ onClose, repo, repositories, graph, onTab, onRepo, onFile, onRun, onNew, onSettings }: {
  onClose: () => void;
  repo: Repository | undefined;
  repositories: Repository[];
  graph: RepoGraph | null;
  onTab: (tab: Tab) => void;
  onRepo: (id: string) => void;
  onFile: (path: string, lines?: [number, number]) => void;
  onRun: (run: Investigation) => void;
  onNew: () => void;
  onSettings: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const [symbols, setSymbols] = useState<SymbolInfo[]>([]);
  const [runs, setRuns] = useState<Investigation[]>([]);
  const repoId = repo?.status === "ready" ? repo.id : undefined;

  useEffect(() => {
    const el = dialog.current!;
    if (!el.open) el.showModal();
    return () => el.close();
  }, []);
  useEffect(() => {
    if (repoId) api.listInvestigations(repoId).then(setRuns, () => setRuns([]));
  }, [repoId]);
  useEffect(() => {
    const q = query.trim();
    if (!repoId || q.length < 2) {
      setSymbols([]);
      return;
    }
    let current = true;
    const timer = window.setTimeout(() => api.symbols(repoId, q).then((s) => current && setSymbols(s), () => current && setSymbols([])), 120);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [query, repoId]);

  const items = useMemo(() => {
    const icon = "size-4 shrink-0 text-ash-500";
    const q = query.trim();
    const all: Item[] = [
      ...(repo ? TABS.map((t, i): Item => ({ id: `tab-${t.id}`, group: repo.name, title: t.label, keys: `Alt ${i + 1}`, also: TAB_WORDS[t.id], icon: <t.icon className={icon} aria-hidden />, run: () => onTab(t.id) })) : []),
      ...runs.slice(0, q ? 30 : 3).map((r): Item => ({ id: r.id, group: "Past runs", title: r.title, detail: `${taskLabel[r.task_type]} · ${relativeTime(r.created_at)}`, icon: <ClockArrowLeft className={icon} aria-hidden />, run: () => onRun(r) })),
      ...repositories.filter((r) => r.id !== repo?.id).map((r): Item => ({ id: r.id, group: "Repositories", title: r.name, detail: r.status === "ready" ? undefined : r.status, icon: <FolderGit2 className={icon} aria-hidden />, run: () => onRepo(r.id) })),
      { id: "new", group: "FORGE", title: "Add a repository", also: "new upload zip clone git", icon: <Plus className={icon} aria-hidden />, run: onNew },
      { id: "settings", group: "FORGE", title: "System status", also: "settings docker key model gemini openai anthropic limits", icon: <Settings className={icon} aria-hidden />, run: onSettings },
    ];
    if (!q) return all;
    const files = (graph?.nodes ?? []).map((n): Item => ({ id: `file-${n.path}`, group: "Files", title: n.path, detail: `${n.lines} lines`, mono: true, icon: <FileCode className={cx("size-4 shrink-0", kindText[fileKind(n.path)])} aria-hidden />, run: () => onFile(n.path) }));
    const rank = (list: Item[], limit: number) =>
      list
        .map((item) => ({ item, score: Math.max(fuzzy(q, item.title), item.also ? fuzzy(q, item.also) * 0.6 : -1) }))
        .filter((e) => e.score > (q.length > 2 ? q.length * 1.1 : 0))
        .sort((a, b) => b.score - a.score)
        .slice(0, limit);
    const groups = [
      rank(all, 7),
      rank(files, 6),
      symbols.slice(0, 7).map((s) => ({ item: { id: `symbol-${s.id}`, group: "Symbols", title: s.qualified_name, detail: `${s.kind} · ${s.path}:${s.start_line}`, mono: true, icon: <SquareFunction className={cx("size-4 shrink-0", kindText[fileKind(s.path ?? "")])} aria-hidden />, run: () => onFile(s.path!, [s.start_line, s.end_line]) } as Item, score: fuzzy(q, s.qualified_name) })),
    ];
    // The group with the best match leads, so Enter does the likely thing. Rows stay under their heading.
    return groups
      .filter((g) => g.length)
      .sort((a, b) => b[0].score - a[0].score)
      .flatMap((g) => [...g].sort((a, b) => a.item.group.localeCompare(b.item.group) && b.score - a.score))
      .map((e) => e.item);
  }, [query, repo, runs, repositories, graph, symbols, onTab, onRun, onRepo, onNew, onSettings, onFile]);

  useEffect(() => setAt(0), [query]);
  const index = Math.min(at, items.length - 1);
  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }, [index]);

  const choose = (item: Item | undefined) => {
    if (!item) return;
    onClose();
    item.run();
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown") setAt((index + 1) % Math.max(1, items.length));
    else if (e.key === "ArrowUp") setAt((index - 1 + items.length) % Math.max(1, items.length));
    else if (e.key === "Enter") choose(items[index]);
    else return;
    e.preventDefault();
  };

  return (
    <dialog
      ref={dialog}
      aria-label="Search or jump to"
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onClick={(e) => e.target === dialog.current && onClose()}
      className="palette mx-auto mt-[12vh] mb-auto w-[min(40rem,calc(100vw-2rem))] overflow-hidden rounded-lg border border-seam-strong bg-iron-850 p-0 text-ash-100"
    >
      <div className="flex max-h-[62vh] flex-col" onKeyDown={onKey}>
        <div className="flex items-center gap-3 border-b border-seam px-4">
          <Search className="size-4 shrink-0 text-ash-500" aria-hidden />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            role="combobox"
            aria-expanded
            aria-controls="palette-list"
            aria-activedescendant={items[index] ? `palette-${items[index].id}` : undefined}
            aria-label="Search or jump to"
            placeholder={repoId ? "Jump to a file, function, past run or screen" : "Jump to a repository or screen"}
            spellCheck={false}
            className="h-12 w-full bg-transparent text-[15px] text-ash-50 outline-none"
          />
          <kbd className="rounded border border-seam-strong bg-iron-900 px-1.5 font-mono text-2xs leading-5 text-ash-300">Esc</kbd>
        </div>
        <ul ref={list} id="palette-list" role="listbox" aria-label="Results" className="min-h-0 overflow-y-auto p-1.5">
          {items.length === 0 && <li className="px-3 py-6 text-[13px] text-ash-300">Nothing matches “{query.trim()}”. Try part of a file or function name.</li>}
          {items.map((item, i) => (
            <li key={item.id} role="presentation">
              {item.group !== items[i - 1]?.group && <p className={cx("px-2.5 pb-1 text-xs text-ash-500", i ? "pt-3" : "pt-1.5")}>{item.group}</p>}
              <div
                id={`palette-${item.id}`}
                role="option"
                aria-selected={i === index}
                onPointerMove={() => i !== index && setAt(i)}
                onClick={() => choose(item)}
                className={cx("flex h-9 cursor-pointer items-center gap-3 rounded-md px-2.5", i === index && "bg-iron-750")}
              >
                {item.icon}
                <span className={cx("min-w-0 truncate", item.mono ? "font-mono text-xs" : "text-[13px]", i === index ? "text-ash-50" : "text-ash-100")}>{item.title}</span>
                {item.detail && <span className={cx("truncate text-xs text-ash-500", item.mono ? "min-w-0 shrink-[2] font-mono" : "shrink-0")}>{item.detail}</span>}
                <span className="ml-auto flex shrink-0 items-center gap-1">
                  {i === index ? <CornerDownLeft className="size-3.5 text-ash-300" aria-label="Enter" /> : item.keys && <kbd className="font-mono text-2xs text-ash-500">{item.keys}</kbd>}
                </span>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </dialog>
  );
}
