import { ClockArrowLeft } from "lucide-react";
import { TABS } from "../components/RepoHeader";
import { EmptyState, ErrorBanner, Skeleton, StateDot, temperText } from "../components/ui";
import { usePolling } from "../hooks/usePolling";
import { confidenceTemper, number, relativeTime, runTemper, taskLabel } from "../lib/format";
import { api } from "../services/api";
import type { Investigation } from "../types/api";

export function HistoryView({ repoId, onOpen }: { repoId: string; onOpen: (inv: Investigation) => void }) {
  const history = usePolling(() => api.listInvestigations(repoId), 5000, [repoId]);
  const open = (inv: Investigation, row: HTMLElement) => {
    row.querySelector("[data-title]")?.classList.add("run-title");
    onOpen(inv);
  };
  return (
    <div className="px-6 py-6">
      <h2 className="mb-1 text-[15px] font-semibold text-ash-50">Investigation history</h2>
      <p className="mb-4 text-[13px] text-ash-300">Every run is stored with its request, event trace, evidence, verification results and token usage.</p>
      {history.loading && <Skeleton className="h-32" />}
      {history.error && <ErrorBanner message={history.error} />}
      {history.data?.length === 0 && (
        <EmptyState icon={<ClockArrowLeft className="size-5" aria-hidden />} title="No investigations yet">Ask a question, debug an error, review a file or generate tests; each run appears here.</EmptyState>
      )}
      {history.data && history.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[44rem] text-[13px]">
            <thead className="text-left text-xs text-ash-500">
              <tr className="border-b border-seam">
                <th className="py-2 pr-3 font-semibold">Started</th>
                <th className="pr-3 font-semibold">Task</th>
                <th className="pr-3 font-semibold">Request</th>
                <th className="pr-3 font-semibold">Status</th>
                <th className="pr-3 font-semibold">Confidence</th>
                <th className="pr-3 text-right font-semibold">Rounds</th>
                <th className="text-right font-semibold">Tokens</th>
              </tr>
            </thead>
            <tbody>
              {history.data.map((inv) => {
                const TaskIcon = TABS.find((t) => t.id === (inv.task_type === "testgen" ? "tests" : inv.task_type))?.icon;
                return (
                <tr key={inv.id} className="cursor-pointer border-b border-seam transition-colors duration-150 hover:bg-iron-850" onClick={(e) => open(inv, e.currentTarget)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && open(inv, e.currentTarget)}>
                  <td className="py-2 pr-3 whitespace-nowrap text-ash-500">{relativeTime(inv.created_at)}</td>
                  <td className="pr-3 text-ash-300"><span className="flex items-center gap-1.5">{TaskIcon && <TaskIcon className="size-3.5 text-ash-500" aria-hidden />}{taskLabel[inv.task_type]}</span></td>
                  <td className="max-w-[28rem] truncate pr-3 text-ash-100" title={inv.title}><span data-title>{inv.title}</span></td>
                  <td className="pr-3"><span className="flex items-center gap-1.5"><StateDot state={runTemper(inv.status)} /><span className={temperText[runTemper(inv.status)]}>{inv.status}</span></span></td>
                  <td className={`pr-3 ${temperText[confidenceTemper(inv.confidence)]}`}>{inv.confidence ?? "—"}</td>
                  <td className="pr-3 text-right font-mono text-ash-300">{inv.metrics?.research_rounds ?? "—"}</td>
                  <td className="text-right font-mono text-ash-300">{number(inv.metrics?.total_tokens)}</td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
