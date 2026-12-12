import type { Temper } from "../components/ui";

export const number = (value: number | undefined | null): string => (value == null ? "—" : value.toLocaleString("en-US"));

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

/** "21" for a one-line range, "21–30" otherwise (never "21–21"). */
export const lineRange = (start: number, end?: number | null): string => (end == null || end === start ? `${start}` : `${start}–${end}`);

export function clockTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-US", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function repoTemper(status: string): Temper {
  return ({ pending: "queued", indexing: "hot", ready: "verified", failed: "failed" } as Record<string, Temper>)[status] ?? "idle";
}

export function runTemper(status: string): Temper {
  return ({ running: "hot", queued: "queued", completed: "verified", passed: "verified", failed: "failed", error: "failed", timeout: "failed" } as Record<string, Temper>)[status] ?? "idle";
}

export function confidenceTemper(level: string | null | undefined): Temper {
  return ({ high: "verified", medium: "partial", low: "unworked" } as Record<string, Temper>)[level ?? ""] ?? "idle";
}

export function verdictTemper(verdict: string | null | undefined): Temper {
  return ({ supported: "verified", partially_supported: "partial", unsupported: "unworked" } as Record<string, Temper>)[verdict ?? ""] ?? "idle";
}

export const verdictLabel = (verdict: string | null | undefined): string =>
  ({ supported: "Supported", partially_supported: "Partly supported", unsupported: "Not supported" } as Record<string, string>)[verdict ?? ""] ?? "Not judged";

export const taskLabel: Record<string, string> = { ask: "Ask", debug: "Debug", review: "Review", testgen: "Tests" };
