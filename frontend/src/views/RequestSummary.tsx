// The request behind an open run, quoted in full, in place of an empty form. The form comes back
// (prefilled) through "Edit and rerun", or empty through the "New …" action.
import { Bug, FlaskConical, ListChecks, MessageSquareText, Pencil, Plus, Square } from "lucide-react";
import { forwardRef, useState, type ReactNode } from "react";
import { Button } from "../components/ui";
import { lineRange, relativeTime } from "../lib/format";
import type { Investigation, TaskType } from "../types/api";

const ICON: Record<TaskType, ReactNode> = {
  ask: <MessageSquareText className="size-4" aria-hidden />,
  debug: <Bug className="size-4" aria-hidden />,
  review: <ListChecks className="size-4" aria-hidden />,
  testgen: <FlaskConical className="size-4" aria-hidden />,
};

export const NEW_LABEL: Record<TaskType, string> = { ask: "New question", debug: "New bug", review: "New review", testgen: "New target" };
const VERB: Record<TaskType, string> = { ask: "Asked", debug: "Reported", review: "Requested", testgen: "Requested" };

/** The headline, plus any long part of the request that stays folded (a stack trace, pasted code). */
function describe(inv: Investigation): { headline: string; notes: string[]; folded?: { label: string; body: string } } {
  const r = inv.request ?? {};
  switch (inv.task_type) {
    case "ask":
      return { headline: r.question ?? inv.title, notes: [] };
    case "debug":
      return { headline: r.description ?? inv.title, notes: [], folded: r.error_text ? { label: "Error output", body: r.error_text } : undefined };
    case "review": {
      const notes = r.focus ? [`Focus: ${r.focus}`] : [];
      if (r.code) return { headline: `Review of a pasted ${r.language && r.language !== "unknown" ? r.language : "code"} snippet`, notes, folded: { label: "Code", body: r.code } };
      return { headline: `Review of ${r.path}${r.start_line ? `, lines ${lineRange(r.start_line, r.end_line)}` : ""}`, notes };
    }
    case "testgen":
      return { headline: r.target_name ? `Tests for ${r.target_name}` : inv.title, notes: r.instructions ? [`Instructions: ${r.instructions}`] : [] };
  }
}

export const RequestSummary = forwardRef<HTMLHeadingElement, { investigation: Investigation; onEdit?: () => void; onStop?: () => Promise<void>; onNew: () => void }>(
  function RequestSummary({ investigation, onEdit, onStop, onNew }, headingRef) {
    const [stopping, setStopping] = useState(false);
    const { headline, notes, folded } = describe(investigation);
    const lines = folded ? folded.body.split("\n").length : 0;
    return (
      <section aria-label="Request" className="rounded-lg border border-seam bg-iron-850 px-4 py-3">
        <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
          <div className="flex min-w-0 flex-1 basis-80 items-start gap-2.5">
            <span className="mt-[3px] text-ash-500">{ICON[investigation.task_type]}</span>
            <div className="min-w-0 flex-1">
              {/* tabIndex -1: focus lands here when a run is opened from History */}
              <h2 ref={headingRef} tabIndex={-1} className="run-title w-fit max-w-prose text-[15px] font-semibold break-words whitespace-pre-line text-ash-50">
                {headline}
              </h2>
              <p className="mt-0.5 text-xs text-ash-500">
                {VERB[investigation.task_type]} {relativeTime(investigation.created_at)}
                {notes.map((note) => (
                  <span key={note}> · {note}</span>
                ))}
              </p>
              {folded && (
                <details className="group mt-2">
                  <summary className="cursor-pointer text-xs text-ash-300 select-none hover:text-ash-50">
                    {folded.label} ({lines} {lines === 1 ? "line" : "lines"})
                  </summary>
                  <pre className="mt-2 max-h-64 overflow-auto rounded-md border border-seam bg-iron-950 p-2 font-mono text-xs leading-[1.6] whitespace-pre text-ash-300">{folded.body}</pre>
                </details>
              )}
            </div>
          </div>
          <div className="flex shrink-0 gap-2">
            {onStop && (
              <Button
                icon={<Square className="size-3 fill-current" aria-hidden />}
                busy={stopping}
                onClick={() => {
                  setStopping(true);
                  void onStop().finally(() => setStopping(false));
                }}
              >
                Stop
              </Button>
            )}
            {onEdit && (
              <Button variant="ghost" icon={<Pencil className="size-3.5" aria-hidden />} onClick={onEdit}>
                Edit and rerun
              </Button>
            )}
            <Button icon={<Plus className="size-3.5" aria-hidden />} onClick={onNew}>
              {NEW_LABEL[investigation.task_type]}
            </Button>
          </div>
        </div>
      </section>
    );
  },
);

/** One line under an empty form: the latest run of this kind, so a used tab never looks blank. */
export function LastRunLink({ investigation, onOpen }: { investigation: Investigation; onOpen: () => void }) {
  const { headline } = describe(investigation);
  return (
    <p className="flex min-w-0 items-baseline gap-2 text-xs text-ash-500">
      <span className="shrink-0">{investigation.status === "running" ? "Running now" : `Last run, ${relativeTime(investigation.created_at)}`}:</span>
      <button type="button" onClick={(e) => { e.currentTarget.classList.add("run-title"); onOpen(); }} className="min-w-0 truncate text-left text-steel underline-offset-3 hover:text-ash-50 hover:underline" title={headline}>
        {headline}
      </button>
    </p>
  );
}
