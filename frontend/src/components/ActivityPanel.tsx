// Live agent activity: the heat line (where the workflow is) plus the event log (what it is doing).
// Everything here comes from investigation_events rows written by the backend nodes; nothing is animated
// on a timer.
import { CircleCheck, CircleX, FileSearch, ListChecks, Route, ScanSearch, ShieldCheck, TriangleExclamationPoint } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { clockTime } from "../lib/format";
import type { AgentEvent } from "../types/api";
import { HeatLine, type LoopBracket, type Station, type StationState } from "./HeatLine";
import { cx, PanelHeader } from "./ui";

const STATIONS: { key: string; label: string }[] = [
  { key: "intake", label: "Intake" },
  { key: "planner", label: "Plan" },
  { key: "researcher", label: "Research" },
  { key: "drafter", label: "Draft" },
  { key: "verifier", label: "Verify" },
  { key: "finalizer", label: "Final" },
];

export function deriveStations(events: AgentEvent[], finished: boolean): { stations: Station[]; rounds: number } {
  const state: Record<string, StationState> = {};
  let rounds = 0;
  for (const event of events) {
    if (event.event_type === "node_start") {
      state[event.node] = "active";
      if (event.node === "researcher") rounds += 1;
      // A new research round re-opens the downstream stations.
      if (event.node === "researcher") ["drafter", "verifier"].forEach((n) => state[n] && (state[n] = "pending"));
    } else if (event.event_type === "node_end" && state[event.node] === "active") {
      state[event.node] = "done";
    } else if (event.event_type === "error" && event.node in state) {
      state[event.node] = "failed";
    }
  }
  const stations = STATIONS.map((s) => {
    let current = state[s.key] ?? "pending";
    if (finished && current === "active") current = "done";
    return { ...s, state: current };
  });
  return { stations, rounds };
}

const PHASE_ICON: Record<string, typeof Route> = {
  planning: Route,
  searching: ScanSearch,
  retrieving: FileSearch,
  tracing: Route,
  drafting: ListChecks,
  verifying: ShieldCheck,
  finalizing: CircleCheck,
};

function EventRow({ event }: { event: AgentEvent }) {
  const phase = (event.data?.phase as string) ?? "";
  const Icon =
    event.event_type === "error" ? CircleX : event.event_type === "warning" ? TriangleExclamationPoint : PHASE_ICON[phase] ?? ListChecks;
  const tone =
    event.event_type === "error"
      ? "text-crack"
      : event.event_type === "warning"
        ? "text-straw"
        : event.event_type === "node_start"
          ? "text-ash-300" // past steps stay neutral: forge orange means "being worked now" (heat line)
          : event.event_type === "verification"
            ? "text-violet"
            : "text-ash-500";
  if (event.event_type === "node_end") return null; // the heat line already shows completion
  const call = event.data?.call as Record<string, unknown> | undefined;
  const evidence = (event.data?.evidence as string[] | undefined) ?? [];
  const steps = (event.data?.steps as string[] | undefined) ?? [];
  return (
    <li className="flex gap-2.5 py-1.5">
      <Icon className={cx("mt-0.5 size-3.5 shrink-0", tone)} aria-hidden />
      <div className="min-w-0 flex-1">
        <p className={cx("max-w-prose text-[13px] leading-snug", event.event_type === "node_start" ? "font-semibold text-ash-50" : "text-ash-100")}>{event.message}</p>
        {call && (
          <p className="mt-0.5 truncate font-mono text-xs text-ash-500" title={JSON.stringify(call)}>
            {Object.entries(call)
              .filter(([k]) => k !== "tool" && k !== "reason")
              .map(([k, v]) => `${k}=${typeof v === "string" ? JSON.stringify(v) : v}`)
              .join(" ")}
          </p>
        )}
        {evidence.length > 0 && event.event_type === "tool_result" && (
          <ul className="mt-0.5 font-mono text-xs text-ash-500">
            {evidence.slice(0, 4).map((loc) => (
              <li key={loc} className="truncate">
                {loc}
              </li>
            ))}
            {evidence.length > 4 && <li>+{evidence.length - 4} more</li>}
          </ul>
        )}
        {steps.length > 0 && (
          <ol className="mt-1 list-decimal pl-4 text-xs text-ash-300">
            {steps.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ol>
        )}
      </div>
      <time className="shrink-0 pt-0.5 font-mono text-2xs text-ash-500">{clockTime(event.ts)}</time>
    </li>
  );
}

export function ActivityPanel({ events, finished, live = false, maxRounds = 3 }: { events: AgentEvent[]; finished: boolean; live?: boolean; maxRounds?: number }) {
  const { stations, rounds } = useMemo(() => deriveStations(events, finished), [events, finished]);
  const listRef = useRef<HTMLOListElement>(null);
  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 120;
    if (nearBottom) list.scrollTop = list.scrollHeight;
  }, [events.length]);
  const loop: LoopBracket | null = rounds > 1 ? { from: 2, to: 4, label: `round ${rounds} of ${maxRounds}` } : null;

  return (
    <section className="flex min-h-0 flex-col" aria-label="Agent activity">
      <PanelHeader title="Agent activity">
        {!finished && events.length > 0 && <span className="text-2xs font-semibold text-forge uppercase">working</span>}
      </PanelHeader>
      <div className="border-b border-seam px-4 pt-5 pb-3">
        <HeatLine stations={stations} loop={loop} ariaLabel="Investigation workflow progress" live={live} />
      </div>
      {/* Announce steps only while a run is live; opening a finished run must not read out its whole trace. */}
      <ol ref={listRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-2" aria-live={live ? "polite" : "off"}>
        {events.length === 0 && <li className="py-2 text-[13px] text-ash-500">Steps appear here as the backend runs them.</li>}
        {events.map((event) => (
          <EventRow key={event.id} event={event} />
        ))}
      </ol>
    </section>
  );
}
