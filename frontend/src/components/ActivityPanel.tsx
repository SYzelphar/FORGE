// Live agent activity: the heat line (where the workflow is) plus the event log (what it is doing).
// Everything here comes from investigation_events rows written by the backend nodes; nothing is animated
// on a timer.
import { CircleCheck, CircleX, FileSearch, ListChecks, Route, ScanSearch, ShieldCheck, Square, TriangleExclamationPoint } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { clockTime } from "../lib/format";
import { describeStep, sinceStart } from "../lib/trace";
import { reducedMotion } from "../lib/motion";
import type { AgentEvent } from "../types/api";
import { HeatLine, type LoopBracket, type Station, type StationState } from "./HeatLine";
import { cx, FileMark, PanelHeader } from "./ui";

const STATIONS: { key: string; label: string }[] = [
  { key: "intake", label: "Intake" },
  { key: "planner", label: "Plan" },
  { key: "researcher", label: "Research" },
  { key: "drafter", label: "Draft" },
  { key: "verifier", label: "Verify" },
  { key: "finalizer", label: "Final" },
];

export function deriveStations(events: AgentEvent[], finished: boolean, stopped = false): { stations: Station[]; rounds: number } {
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
    // A stopped run never finished the step it was on, so that station cools without turning green.
    if (finished && current === "active") current = stopped ? "pending" : "done";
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

function EventRow({ event, since, state, onSeek }: { event: AgentEvent; since: string; state: "past" | "now" | "ahead"; onSeek?: () => void }) {
  const phase = (event.data?.phase as string) ?? "";
  // Green only when the check really passed: every claim supported and no hard issue.
  const allSupported =
    ((event.data?.verdicts as { verdict: string }[] | undefined) ?? []).every((v) => v.verdict === "supported") &&
    !((event.data?.issues as { severity: string }[] | undefined) ?? []).some((i) => i.severity === "error");
  const Icon =
    event.event_type === "error" ? CircleX : event.event_type === "stopped" ? Square : event.event_type === "warning" ? TriangleExclamationPoint : PHASE_ICON[phase] ?? ListChecks;
  const tone =
    event.event_type === "error"
      ? "text-crack"
      : event.event_type === "warning"
        ? "text-straw"
        : event.event_type === "node_start"
          ? "text-ash-300" // past steps stay neutral: forge orange means "being worked now" (heat line)
          : event.event_type === "verification"
            ? (allSupported ? "text-sea" : "text-violet")
            : "text-ash-500";
  if (event.event_type === "node_end") return null; // the heat line already shows completion
  const call = event.data?.call as Record<string, unknown> | undefined;
  const evidence = (event.data?.evidence as string[] | undefined) ?? [];
  const steps = (event.data?.steps as string[] | undefined) ?? [];
  return (
    <li className={cx("relative flex gap-2.5 rounded-md px-2 py-1.5 transition-[opacity,background-color] duration-200", state === "ahead" && "opacity-35", state === "now" && "bg-iron-750")} data-now={state === "now" || undefined}>
      <Icon className={cx("mt-0.5 size-3.5 shrink-0", tone)} aria-hidden />
      <div className="min-w-0 flex-1">
        <p className={cx("max-w-prose text-[13px] leading-snug", event.event_type === "node_start" ? "font-semibold text-ash-50" : "text-ash-100")} title={call ? JSON.stringify(call) : event.message}>{describeStep(event)}</p>
        {typeof call?.reason === "string" && <p className="mt-0.5 text-xs text-ash-500">{call.reason}</p>}
        {evidence.length > 0 && event.event_type === "tool_result" && (
          <ul className="mt-0.5 font-mono text-xs text-ash-500">
            {evidence.slice(0, 4).map((loc) => (
              <li key={loc} className="flex items-center gap-1.5">
                <FileMark path={loc.replace(/:[\d-]+$/, "")} />
                <span className="truncate">{loc}</span>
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
      {onSeek ? (
        <button type="button" onClick={onSeek} title={`${clockTime(event.ts)}. Show the map at this step`} aria-label={`Show the map at ${since}`} className="shrink-0 self-start rounded px-1 pt-0.5 font-mono text-2xs text-ash-500 transition-colors duration-150 hover:bg-iron-700 hover:text-ash-50">{since}</button>
      ) : (
        <time title={clockTime(event.ts)} className="shrink-0 px-1 pt-0.5 font-mono text-2xs text-ash-500">{since}</time>
      )}
    </li>
  );
}

export function ActivityPanel({ events, finished, stopped = false, live = false, maxRounds = 3, replayAt = null, replaying = false, onSeek }: {
  events: AgentEvent[];
  finished: boolean;
  stopped?: boolean;
  live?: boolean;
  maxRounds?: number;
  /** The step a replay is showing; null when the whole run is shown. */
  replayAt?: AgentEvent | null;
  replaying?: boolean;
  onSeek?: (event: AgentEvent) => void;
}) {
  const { stations, rounds } = useMemo(
    () => deriveStations(replayAt ? events.filter((e) => e.id <= replayAt.id) : events, finished && !replayAt, stopped),
    [events, finished, stopped, replayAt],
  );
  const listRef = useRef<HTMLOListElement>(null);
  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 120;
    if (nearBottom) list.scrollTop = list.scrollHeight;
  }, [events.length]);
  useEffect(() => {
    const list = listRef.current;
    const row = list?.querySelector<HTMLElement>("[data-now]");
    if (!list || !row) return;
    // Keep the replayed step in view inside this list only.
    list.scrollTo({ top: row.offsetTop - list.clientHeight / 2 + row.clientHeight / 2, behavior: reducedMotion() ? "auto" : "smooth" });
  }, [replayAt?.id]);
  const loop: LoopBracket | null = rounds > 1 ? { from: 2, to: 4, label: `round ${rounds} of ${maxRounds}` } : null;

  return (
    <section className="flex min-h-0 flex-col" aria-label="Agent activity">
      <PanelHeader title="Agent activity">
        {!finished && events.length > 0 && <span className="text-2xs font-semibold text-forge uppercase">working</span>}
      </PanelHeader>
      <div className="border-b border-seam px-4 pt-5 pb-3">
        <HeatLine stations={stations} loop={loop} ariaLabel="Investigation workflow progress" live={live || replaying} />
      </div>
      {/* Announce steps only while a run is live; opening a finished run must not read out its whole trace. */}
      <ol ref={listRef} className="relative min-h-0 flex-1 overflow-y-auto px-2 py-2" aria-live={live ? "polite" : "off"}>
        {events.length === 0 && <li className="px-2 py-2 text-[13px] text-ash-500">Steps appear here as the backend runs them.</li>}
        {events.map((event) => (
          <EventRow
            key={event.id}
            event={event}
            since={sinceStart(events, event)}
            state={!replayAt || event.id < replayAt.id ? "past" : event.id === replayAt.id ? "now" : "ahead"}
            onSeek={onSeek && (() => onSeek(event))}
          />
        ))}
      </ol>
    </section>
  );
}
