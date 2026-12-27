// A run, watched on the code map. While FORGE works, the files it reads light up as the backend reports
// them. Afterwards the map folds to one line above the answer and can replay the same trace.
import { ChevronDown, Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Replay } from "../hooks/useReplay";
import { reducedMotion } from "../lib/motion";
import { describeStep, marksAt, sinceStart } from "../lib/trace";
import type { AgentEvent, Investigation, RepoGraph } from "../types/api";
import { CodeMap, type Mark } from "./CodeMap";
import { cx } from "./ui";

const LEGEND: { mark: Mark; label: string; dot: string }[] = [
  { mark: "hot", label: "reading now", dot: "bg-forge" },
  { mark: "read", label: "read earlier", dot: "bg-violet" },
  { mark: "cited", label: "cited in the answer", dot: "bg-sea" },
  { mark: "seen", label: "read, not cited", dot: "bg-ash-500" },
];

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const s = Math.max(0, Math.round((now - Date.parse(since)) / 1000));
  return <span className="font-mono text-xs text-ash-300">{Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}</span>;
}

export function InvestigationStage({ graph, investigation, steps, live, replay }: { graph: RepoGraph | null; investigation: Investigation; steps: AgentEvent[]; live: boolean; replay: Replay }) {
  const [open, setOpen] = useState(live);
  const [mounted, setMounted] = useState(live); // the map stays drawn until its fold has closed
  if (open && !mounted) setMounted(true);
  const wasLive = useRef(live);
  useEffect(() => {
    if (live) {
      wasLive.current = true;
      setOpen(true);
      return;
    }
    if (!wasLive.current) return;
    wasLive.current = false;
    // The cited files settle to green, then the map hands over to the answer.
    const timer = window.setTimeout(() => setOpen(false), reducedMotion() ? 0 : 1900);
    return () => window.clearTimeout(timer);
  }, [live]);

  const evidence = investigation.result?.evidence;
  const cited = useMemo(() => (evidence ? new Set(evidence.filter((e) => e.cited).map((e) => e.file_path)) : null), [evidence]);
  const marks = useMemo(() => marksAt(steps, replay.count, live ? null : cited), [steps, replay.count, live, cited]);
  const totals = useMemo(() => marksAt(steps, steps.length, cited), [steps, cited]);
  const current = steps[replay.count - 1];
  const shown = new Set(marks.values());

  if (!graph || (!live && !steps.length)) return null;
  const read = totals.size;
  const citedCount = Array.from(totals.values()).filter((m) => m === "cited").length;

  return (
    <section aria-label={live ? "Investigation in progress" : "Replay of this investigation"} className={cx("overflow-hidden rounded-lg border bg-iron-900", live ? "border-forge/45" : "border-seam")}>
      <div className="flex min-h-11 items-center gap-3 px-3 py-1.5">
        {live ? (
          <span className="station-hot ml-1 size-2.5 shrink-0 rounded-[3px] bg-forge" aria-hidden />
        ) : (
          <button
            type="button"
            onClick={() => {
              if (!open) {
                setOpen(true);
                replay.start();
              } else replay.toggle();
            }}
            aria-label={replay.playing ? "Pause replay" : "Replay this investigation"}
            className="grid size-7 shrink-0 place-items-center rounded-md bg-iron-750 text-ash-50 transition duration-150 hover:bg-temper hover:text-iron-950 active:scale-95"
          >
            {replay.playing ? <Pause className="size-3.5" aria-hidden /> : <Play className="size-3.5" aria-hidden />}
          </button>
        )}
        <p className="min-w-0 flex-1 truncate text-[13px] text-ash-100" aria-live={live ? "polite" : "off"}>
          {live || (open && replay.rewound) ? (
            <span key={current?.id} className="step-in inline-block max-w-full truncate align-bottom">{current ? describeStep(current) : "Starting the investigation"}</span>
          ) : (
            <>FORGE read {read} {read === 1 ? "file" : "files"} {investigation.status === "stopped" ? "before it was stopped" : `and cited ${citedCount}`}. <span className="text-ash-500">Replay to watch it work.</span></>
          )}
        </p>
        {live ? <Elapsed since={investigation.created_at} /> : null}
        {!live && (
          <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-label={open ? "Hide the map" : "Show the map"} className="grid size-7 shrink-0 place-items-center rounded-md text-ash-300 transition-colors duration-150 hover:bg-iron-800 hover:text-ash-50">
            <ChevronDown className={cx("size-4 transition-transform duration-200", open && "rotate-180")} aria-hidden />
          </button>
        )}
      </div>

      <div className={cx("fold", open && "fold-open")} onTransitionEnd={(e) => e.target === e.currentTarget && !open && setMounted(false)}>
        <div className="min-h-0 overflow-hidden" inert={!open}>
          {mounted ? <CodeMap graph={graph} marks={marks} label="Files this investigation touched" className="h-[21rem] border-t border-seam" /> : <div className="h-[21rem]" />}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-seam px-3 py-2 text-xs text-ash-300">
            {!live && (
              <label className="flex min-w-56 flex-1 items-center gap-3">
                <span className="sr-only">Step in the investigation</span>
                <input type="range" min={1} max={Math.max(1, steps.length)} value={replay.count} onChange={(e) => replay.seek(Number(e.target.value))} aria-valuetext={current ? describeStep(current) : undefined} className="scrubber flex-1" style={{ "--at": `${((replay.count - 1) / Math.max(1, steps.length - 1)) * 100}%` } as React.CSSProperties} />
                <span className="w-24 shrink-0 text-right font-mono text-ash-500">{current ? sinceStart(steps, current) : "0:00"} · {replay.count}/{steps.length}</span>
              </label>
            )}
            {LEGEND.filter((l) => shown.has(l.mark)).map((l) => (
              <span key={l.mark} className="flex items-center gap-1.5"><span className={cx("size-2 rounded-[2px]", l.dot)} aria-hidden />{l.label}</span>
            ))}
            {live && !marks.size && <span className="text-ash-500">Files light up here as FORGE reads them.</span>}
          </div>
        </div>
      </div>
    </section>
  );
}
