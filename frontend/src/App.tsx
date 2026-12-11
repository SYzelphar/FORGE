import { Menu, Plus, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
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
import { InvestigationResultView } from "./views/InvestigationResult";
import { NewRepositoryView } from "./views/NewRepositoryView";
import { OverviewView } from "./views/OverviewView";
import { SearchView } from "./views/SearchView";
import { SettingsView } from "./views/SettingsView";
import { AskComposer, DebugComposer, ReviewComposer, SandboxNotice, TestGenComposer } from "./views/TaskComposers";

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

  const pendingLocations = useMemo(
    () => Array.from(new Set(events.filter((e) => e.event_type === "tool_result").flatMap((e) => (e.data?.evidence as string[] | undefined) ?? []))),
    [events],
  );

  const openInvestigation = (inv: Investigation) => {
    setActive((prev) => ({ ...prev, [`${inv.repo_id}:${inv.task_type}`]: inv.id }));
    setTab(TASK_TAB[inv.task_type]);
  };

  const selectRepo = (id: string) => {
    setSelectedId(id);
    setView("repo");
    setDrawerOpen(false);
  };

  const llmReady = !!status.data?.llm.configured;
  const llmHint = status.data?.llm.setup_hint;
  const finished = investigation ? investigation.status !== "running" : false;

  const composer = (() => {
    if (!repo) return null;
    const props = { repoId: repo.id, llmReady, llmHint, onStarted: openInvestigation };
    switch (tab) {
      case "ask": return <AskComposer {...props} />;
      case "debug": return <DebugComposer {...props} />;
      case "review": return <ReviewComposer {...props} />;
      case "tests": return <TestGenComposer {...props} status={status.data} />;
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
                <HistoryView repoId={repo.id} onOpen={openInvestigation} />
              </main>
            )}
            {task && (
              <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto xl:flex-row xl:overflow-hidden">
                <main className="relative min-w-0 flex-1 px-6 py-6 xl:overflow-y-auto">
                  {repo.status !== "ready" ? (
                    <Notice>This repository is {repo.status}. Investigations are available once it is indexed.</Notice>
                  ) : (
                    <div className="mx-auto flex max-w-4xl flex-col gap-6">
                      {composer}
                      {streamError && <ErrorBanner message={streamError} />}
                      {activeInvestigationId && (
                        <section aria-label="Findings">
                          <h2 className="mb-3 text-[15px] font-semibold text-ash-50">{investigation?.title ?? "Investigation"}</h2>
                          <InvestigationResultView investigation={investigation} onEvidence={setFocusedEvidence} sandboxNote={<SandboxNotice status={status.data} />} />
                        </section>
                      )}
                    </div>
                  )}
                </main>
                <aside className="flex shrink-0 flex-col border-t border-seam bg-iron-850 xl:w-[24rem] xl:border-t-0 xl:border-l 2xl:w-[27rem]">
                  <div className="flex h-[22rem] min-h-0 flex-col border-b border-seam xl:h-[45%]">
                    <ActivityPanel events={events} finished={finished} maxRounds={(status.data?.limits.max_research_rounds as number) ?? 3} />
                  </div>
                  <div className="flex h-[28rem] min-h-0 flex-col xl:h-auto xl:flex-1">
                    <EvidencePanel evidence={investigation?.result?.evidence ?? []} pendingLocations={pendingLocations} focusedId={focusedEvidence} onFocus={setFocusedEvidence} />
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
