// Turns an investigation's stored events into what the map shows at any step. Nothing here is invented:
// every mark comes from an evidence location a tool really returned, in the order it was returned.
import type { Mark } from "../components/CodeMap";
import type { AgentEvent } from "../types/api";

/** The steps worth showing: "node_end" only repeats what the next step already says. */
export const traceSteps = (events: AgentEvent[]): AgentEvent[] => events.filter((e) => e.event_type !== "node_end");

const pathOf = (location: string): string => location.replace(/:\d+(?:-\d+)?$/, "");

function filesOf(event: AgentEvent): string[] {
  const found = ((event.data?.evidence as string[] | undefined) ?? []).map(pathOf);
  const call = event.data?.call as Record<string, unknown> | undefined;
  const asked = call?.path ?? call?.file_path;
  return typeof asked === "string" ? [...found, asked] : found;
}

/**
 * Marks after `count` steps. Files from the newest result are hot until the agent moves on; when the
 * trace is complete (`cited` given), the files the answer rests on are cited and the rest only seen.
 */
export function marksAt(steps: AgentEvent[], count: number, cited: ReadonlySet<string> | null): Map<string, Mark> {
  const marks = new Map<string, Mark>();
  let hot: string[] = [];
  for (const step of steps.slice(0, count)) {
    const files = step.event_type === "tool_result" || step.event_type === "tool_call" ? filesOf(step) : [];
    if (files.length || (step.event_type === "node_start" && step.node !== "researcher")) {
      hot.forEach((f) => marks.set(f, "read"));
      hot = files;
    }
    files.forEach((f) => marks.set(f, "hot"));
  }
  if (cited && count >= steps.length) {
    for (const path of marks.keys()) marks.set(path, cited.has(path) ? "cited" : "seen");
    cited.forEach((path) => marks.set(path, "cited"));
  }
  return marks;
}

const quote = (v: unknown): string => `“${String(v)}”`;

/** One plain sentence for a step: what FORGE did, and to what. */
export function describeStep(event: AgentEvent): string {
  const call = event.data?.call as Record<string, unknown> | undefined;
  if (event.event_type === "tool_call" && call) {
    const subject = call.query ?? call.name ?? call.symbol ?? call.path ?? call.file_path;
    if (subject == null) return event.message;
    if (call.tool === "search_code") return `Searching the code for ${quote(subject)}`;
    if (String(call.tool).includes("caller")) return `Finding what calls ${String(subject)}`;
    if (String(call.tool).startsWith("read")) return `Reading ${String(subject)}`;
    return `Looking up ${String(subject)}`;
  }
  if (event.event_type === "tool_result") {
    const places = (event.data?.evidence as string[] | undefined) ?? [];
    if (!event.data?.ok && event.data?.error) return event.message;
    if (!places.length) return "Nothing matched";
    const files = new Set(places.map(pathOf)).size;
    return `Found ${places.length} ${places.length === 1 ? "place" : "places"} in ${files} ${files === 1 ? "file" : "files"}`;
  }
  return event.message;
}

/** "1:42" since the run began. */
export function sinceStart(events: AgentEvent[], event: AgentEvent): string {
  const seconds = Math.max(0, Math.round((Date.parse(event.ts) - Date.parse(events[0].ts)) / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
