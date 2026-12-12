// The workspace's signature: a process drawn as a bar of steel being worked. The station being worked
// glows at forge heat; a finished station cools through the temper colours to temper blue; a failed one
// cracks red. Used for both the agent workflow and the indexing pipeline, driven by real backend state.
import { useEffect, useRef } from "react";
import { cx } from "./ui";

export type StationState = "pending" | "active" | "done" | "failed";

export interface Station {
  key: string;
  label: string;
  state: StationState;
}

export interface LoopBracket {
  from: number; // station index where the loop re-enters
  to: number; // station index that sends work back
  label: string;
}

const nodeClass: Record<StationState, string> = {
  pending: "border-seam-strong bg-iron-900",
  active: "border-forge station-hot",
  done: "border-temper bg-temper",
  failed: "border-crack bg-crack",
};

/**
 * `live` says the process is running now. A station plays the cooling motion only when it is seen
 * finishing during a live run; a run that is already finished (opened from History, or an indexed
 * repository) renders at rest in temper blue. WHY: forge colours mean "being worked now" (Heat Rule),
 * so replaying the cooling on every mount made old runs look as if they were starting again.
 */
export function HeatLine({ stations, loop, ariaLabel, live = false }: { stations: Station[]; loop?: LoopBracket | null; ariaLabel: string; live?: boolean }) {
  const columns = `repeat(${stations.length}, minmax(0, 1fr))`;
  const previous = useRef<{ live: boolean; states: Record<string, StationState> }>({ live: false, states: {} });
  const cooling = useRef(new Set<string>());
  for (const station of stations) {
    const before = previous.current.states[station.key];
    if (station.state !== "done") cooling.current.delete(station.key);
    // The last station finishes in the same update that ends the run, so "was live" counts too.
    else if (before && before !== "done" && (live || previous.current.live)) cooling.current.add(station.key);
    else if (before !== "done") cooling.current.delete(station.key);
  }
  useEffect(() => {
    previous.current = { live, states: Object.fromEntries(stations.map((s) => [s.key, s.state])) };
  });
  return (
    <div aria-label={ariaLabel} role="group" className="select-none">
      {loop && (
        <div className="mb-1 grid" style={{ gridTemplateColumns: columns }}>
          <div
            className="relative h-4 border-x border-t border-violet/70"
            style={{
              gridColumn: `${loop.from + 1} / ${loop.to + 2}`,
              // run from the centre of the first station to the centre of the last (half a column each side)
              marginLeft: `calc(100% / ${2 * (loop.to - loop.from + 1)})`,
              marginRight: `calc(100% / ${2 * (loop.to - loop.from + 1)})`,
            }}
          >
            <span className="absolute -top-2 left-1/2 -translate-x-1/2 bg-iron-850 px-1.5 text-2xs font-semibold text-violet">{loop.label}</span>
          </div>
        </div>
      )}
      <ol className="grid items-start" style={{ gridTemplateColumns: columns }}>
        {stations.map((station, index) => (
          <li key={station.key} className="relative flex flex-col items-center gap-1.5">
            {index > 0 && (
              <span
                aria-hidden
                className={cx(
                  "absolute top-[5px] right-1/2 h-0.5 w-full",
                  station.state === "pending" ? "bg-seam-strong" : "bg-temper/60",
                )}
              />
            )}
            {/* key includes state so the cooling animation runs exactly once, when the station finishes live */}
            <span key={station.state} className={cx("relative z-10 size-3 rounded-[3px] border-2", nodeClass[station.state], cooling.current.has(station.key) && "station-cooling")} />
            <span
              className={cx(
                "text-2xs font-semibold tracking-wide uppercase",
                station.state === "active" ? "text-forge" : station.state === "failed" ? "text-crack" : station.state === "done" ? "text-ash-300" : "text-ash-500",
              )}
            >
              {station.label}
              <span className="sr-only"> — {station.state}</span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
