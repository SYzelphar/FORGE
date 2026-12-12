import { Menu, Plus, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ActivityPanel } from "./components/ActivityPanel";
import { EvidencePanel } from "./components/EvidencePanel";
import { RepoHeader, type Tab } from "./components/RepoHeader";
import { ForgeMark, Sidebar } from "./components/Sidebar";
import { Button, EmptyState, ErrorBanner, Notice } from "./components/ui";
import { useInvestigation } from "./hooks/useInvestigation";
import { usePolling } from "./hooks/usePolling";
import { api } from "./services/api";
import type { Investigation, Repository, TaskType } from "./types/api";
import { HistoryView } from "./views/HistoryView";
import type { FrameLine } from "./components/EvidencePanel";
import { InvestigationResultView } from "./views/InvestigationResult";
import { NewRepositoryView } from "./views/NewRepositoryView";
import { OverviewView } from "./views/OverviewView";
import { SearchView } from "./views/SearchView";
import { SettingsView } from "./views/SettingsView";
import { LastRunLink, RequestSummary } from "./views/RequestSummary";
import { AskComposer, DebugComposer, ExistingTestsPanel, ReviewComposer, SandboxNotice, TestGenComposer } from "./views/TaskComposers";

type View = "repo" | "new" | "settings";

const TAB_TASK: Partial<Record<Tab, TaskType>> = { ask: "ask", debug: "debug", review: "review", tests: "testgen" };
const TASK_TAB: Record<TaskType, Tab> = { ask: "ask", debug: "debug", review: "review", testgen: "tests" };

export default function App() {
  const [view, setView] = useState<View>("repo");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [active, setActive] = useState<Record<string, string>>({});
  const [focusedEvidence, setFocusedEvidence] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  // Runs we already hold (from History or the start call), so their request shows before the fetch lands.
  const [knownRuns, setKnownRuns] = useState<Record<string, Investigation>>({});
  // The open run whose form is expanded for "Edit and rerun" (null: the form stays folded away).
  const [editing, setEditing] = useState<string | null>(null);
  const [focusRun, setFocusRun] = useState<string | null>(null);
  const requestHeading = useRef<HTMLHeadingElement>(null);
  const citationChip = useRef<HTMLElement | null>(null);
  const [evidenceTick, setEvidenceTick] = useState(0);

  const status = usePolling(() => api.systemStatus(), 30_000, []);
  const [anyIndexing, setAnyIndexing] = useState(false);
  const repos = usePolling(() => api.listRepositories(), anyIndexing ? 1500 : 10_000, []);

  useEffect(() => {
    setAnyIndexing(!!repos.data?.some((r) => r.status === "pending" || r.status === "indexing"));
    if (!selectedId && repos.data?.length) setSelectedId(repos.data[0].id);
    if (!repos.loading && repos.data?.length === 0 && view === "repo") setView("new");
  }, [repos.data, repos.loading, selectedId, view]);

  const repo: Repository | undefined = repos.data?.find((r) => r.id === selectedId);
  const task = TAB_TASK[tab];
  const activeKey = repo && task ? `${repo.id}:${task}` : null;
  const activeInvestigationId = activeKey ? active[activeKey] ?? null : null;
  const { investigation, events, error: streamError } = useInvestigation(activeInvestigationId);

  useEffect(() => setFocusedEvidence(null), [activeInvestigationId]);
  const shownRun = investigation ?? (activeInvestigationId ? knownRuns[activeInvestigationId] ?? null : null);

  // After opening a run from History, move focus to its request so keyboard and screen-reader users
  // land on what they opened instead of on <body>.
  useEffect(() => {
    if (focusRun && focusRun === activeInvestigationId) {
      requestHeading.current?.focus();
      setFocusRun(null);
    }
  }, [focusRun, activeInvestigationId, shownRun]);

  // The newest earlier run of this tab's kind, offered under an empty form.
  const history = usePolling(() => (repo && task ? api.listInvestigations(repo.id) : Promise.resolve([] as Investigation[])), null, [repo?.id, task, activeInvestigationId]);
  const lastRun = !activeInvestigationId && task ? history.data?.find((inv) => inv.task_type === task) : undefined;

  const pendingLocations = useMemo(
    () => Array.from(new Set(events.filter((e) => e.event_type === "tool_result").flatMap((e) => (e.data?.evidence as string[] | undefined) ?? []))),
    [events],
  );

  const openInvestigation = (inv: Investigation, opts: { focus?: boolean } = {}) => {
    setKnownRuns((prev) => ({ ...prev, [inv.id]: inv }));
    setActive((prev) => ({ ...prev, [`${inv.repo_id}:${inv.task_type}`]: inv.id }));
    setEditing(null);
    setTab(TASK_TAB[inv.task_type]);
    if (opts.focus) setFocusRun(inv.id);
  };

  const closeRun = () => {
    if (!activeKey) return;
    setActive((prev) => {
      const next = { ...prev };
      delete next[activeKey];
      return next;
    });
    setEditing(null);
  };

  const openEvidence = (id: string, from?: HTMLElement) => {
    citationChip.current = from ?? null;
    setFocusedEvidence(id);
    setEvidenceTick((n) => n + 1);
  };
  const backToCitation = () => {
    const chip = citationChip.current;
    if (!chip?.isConnected) return;
    chip.scrollIntoView({ behavior: "smooth", block: "center" });
    chip.focus({ preventScroll: true });
  };

  const frames: FrameLine[] = ((investigation?.result?.signals?.frames as any[] | undefined) ?? [])
    .filter((f) => f.repo_path && typeof f.line === "number")
    .map((f) => ({ path: f.repo_path as string, line: f.line as number }));

  const selectRepo = (id: string) => {
    setSelectedId(id);
    setView("repo");
    setDrawerOpen(false);
  };

  const llmReady = !!status.data?.llm.configured;
  const llmHint = status.data?.llm.setup_hint;
  const finished = investigation ? investigation.status !== "running" : false;

  const isEditing = !!activeInvestigationId && editing === activeInvestigationId;
  const composer = (() => {
    if (!repo) return null;
    // Editing prefills from the open run; the key remounts the form so the prefill applies each time.
    const initial = isEditing && shownRun ? { ...shownRun.request, symbol_name: shownRun.request?.target_name ?? shownRun.result?.target?.qualified_name } : null;
    const key = isEditing ? `edit-${activeInvestigationId}` : "new";
    const props = { repoId: repo.id, llmReady, llmHint, onStarted: (inv: Investigation) => openInvestigation(inv), initial, onCancel: isEditing ? () => setEditing(null) : undefined };
    switch (tab) {
      case "ask": return <AskComposer key={key} {...props} />;
      case "debug": return <DebugComposer key={key} {...props} />;
      case "review": return <ReviewComposer key={key} {...props} />;
      case "tests": return <TestGenComposer key={key} {...props} />;
      default: return null;
    }
  })();

  return (
    <div className="flex h-full overflow-hidden">
      {/* Sidebar: fixed rail on wide screens, drawer below 1024px */}
      <div className="hidden w-62 shrink-0 border-r border-seam lg:block">
        <Sidebar repositories={repos.data} loading={repos.loading} selectedId={selectedId} view={view} onSelect={selectRepo} onNew={() => setView("new")} onSettings={() => setView("settings")} />
      </div>
      {drawerOpen && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <button type="button" aria-label="Close navigation" className="absolute inset-0 bg-iron-950/70" onClick={() => setDrawerOpen(false)} />
          <div className="relative h-full w-72 border-r border-seam shadow-[8px_0_24px_rgba(0,0,0,0.4)]">
            <Sidebar repositories={repos.data} loading={repos.loading} selectedId={selectedId} view={view} onSelect={selectRepo} onNew={() => { setView("new"); setDrawerOpen(false); }} onSettings={() => { setView("settings"); setDrawerOpen(false); }} />
            <button type="button" aria-label="Close navigation" onClick={() => setDrawerOpen(false)} className="absolute top-3.5 right-3 rounded p-1 text-ash-300 hover:text-ash-50"><X className="size-4" /></button>
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 items-center gap-3 border-b border-seam bg-iron-950 px-4 lg:hidden">
          <button type="button" aria-label="Open navigation" onClick={() => setDrawerOpen(true)} className="rounded p-1 text-ash-300 hover:text-ash-50"><Menu className="size-5" /></button>
          <ForgeMark className="h-2 w-6" />
          <span className="text-sm font-bold tracking-[0.18em] text-ash-50">FORGE</span>
        </div>

        {repos.error && !repos.data && <div className="p-6"><ErrorBanner title="Backend unavailable" message={repos.error} /></div>}

        {view === "new" && (
          <main className="relative min-h-0 flex-1 overflow-y-auto">
            <NewRepositoryView status={status.data} onCreated={(created) => { void repos.reload(); setSelectedId(created.id); setTab("overview"); setView("repo"); }} />
          </main>
        )}

        {view === "settings" && (
          <main className="relative min-h-0 flex-1 overflow-y-auto">
            <SettingsView status={status.data} error={status.error} onRefresh={() => void status.reload()} />
          </main>
        )}

        {view === "repo" && !repo && !repos.loading && repos.data && (
          <main className="flex-1 p-8">
            <EmptyState title="No repository selected">
              <p className="mb-3">Add a repository to start investigating it.</p>
              <Button variant="primary" icon={<Plus className="size-3.5" aria-hidden />} onClick={() => setView("new")}>New repository</Button>
            </EmptyState>
          </main>
        )}

        {view === "repo" && repo && (
          <>
            <RepoHeader repo={repo} tab={tab} onTab={setTab} />
            {tab === "overview" && (
              <main className="relative min-h-0 flex-1 overflow-y-auto">
                <OverviewView repo={repo} onReindexed={() => void repos.reload()} onDeleted={() => { setSelectedId(null); void repos.reload(); }} />
              </main>
            )}
            {tab === "search" && (
              <main className="relative min-h-0 flex-1 overflow-y-auto">
                {repo.status === "ready" ? <SearchView repoId={repo.id} /> : <div className="p-6"><Notice>Search is available once indexing finishes.</Notice></div>}
              </main>
            )}
            {tab === "history" && (
              <main className="relative min-h-0 flex-1 overflow-y-auto">
                <HistoryView repoId={repo.id} onOpen={(inv) => openInvestigation(inv, { focus: true })} />
              </main>
            )}
            {task && (
              <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto xl:flex-row xl:overflow-hidden">
                <main className="relative min-w-0 flex-1 px-6 py-6 xl:overflow-y-auto">
                  {repo.status !== "ready" ? (
                    <Notice>This repository is {repo.status}. Investigations are available once it is indexed.</Notice>
                  ) : (
                    <div className="mx-auto flex max-w-4xl flex-col gap-6">
                      {/* With a run open the result leads: the request is quoted in full and the empty
                          form folds away (critique 2026-12-12: answers sat below a blank composer). */}
                      {(!activeInvestigationId || isEditing) && composer}
                      {lastRun && <LastRunLink investigation={lastRun} onOpen={() => openInvestigation(lastRun, { focus: true })} />}
                      {streamError && <ErrorBanner message={streamError} />}
                      {activeInvestigationId && (
                        <section aria-label="Findings" className="flex flex-col gap-5">
                          {shownRun && !isEditing && (
                            <RequestSummary
                              ref={requestHeading}
                              investigation={shownRun}
                              onEdit={shownRun.status === "running" ? undefined : () => setEditing(activeInvestigationId)}
                              onNew={closeRun}
                            />
                          )}
                          <InvestigationResultView investigation={investigation} onEvidence={openEvidence} sandboxNote={<SandboxNotice status={status.data} />} />
                        </section>
                      )}
                      {tab === "tests" && <ExistingTestsPanel repoId={repo.id} status={status.data} />}
                    </div>
                  )}
                </main>
                <aside className="flex shrink-0 flex-col border-t border-seam bg-iron-850 xl:w-[24rem] xl:border-t-0 xl:border-l 2xl:w-[27rem]">
                  <div className="flex h-[22rem] min-h-0 flex-col border-b border-seam xl:h-[45%]">
                    <ActivityPanel events={events} finished={finished} live={investigation?.status === "running"} maxRounds={(status.data?.limits.max_research_rounds as number) ?? 3} />
                  </div>
                  <div className="flex h-[28rem] min-h-0 flex-col xl:h-auto xl:flex-1">
                    <EvidencePanel evidence={investigation?.result?.evidence ?? []} pendingLocations={pendingLocations} focusedId={focusedEvidence} focusTick={evidenceTick} onFocus={setFocusedEvidence} onBack={backToCitation} frames={frames} />
                  </div>
                </aside>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
