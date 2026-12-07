import { CircleCheck, CircleX, Play, Save } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Button, cx, ErrorBanner, Notice, SectionHeading, StateDot, temperText } from "../components/ui";
import { runTemper } from "../lib/format";
import { api, ApiError } from "../services/api";
import type { GeneratedTest, InvestigationResult, TestRun } from "../types/api";

/** Polls a sandbox run until it reaches a terminal state. */
export function useTestRun(initial: TestRun | null) {
  const [run, setRun] = useState<TestRun | null>(initial);
  useEffect(() => setRun(initial), [initial]);
  useEffect(() => {
    if (!run || !["queued", "running"].includes(run.status)) return;
    const timer = window.setTimeout(() => {
      api.getTestRun(run.id).then(setRun).catch(() => undefined);
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [run]);
  return run;
}

export function TestRunView({ run }: { run: TestRun }) {
  const state = runTemper(run.status);
  const summary = run.summary ?? {};
  const [showOutput, setShowOutput] = useState(run.status === "error");
  return (
    <div className="rounded-lg border border-seam bg-iron-850 p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <StateDot state={state} />
        <span className={cx("text-[13px] font-semibold", temperText[state])}>
          {run.status === "queued" ? "queued" : run.status === "running" ? "running in sandbox…" : run.status}
        </span>
        <span className="font-mono text-xs text-ash-300">{run.kind === "prepare" ? "dependency install" : run.target}</span>
        {summary.tests != null && (
          <span className="font-mono text-xs text-ash-300">
            {summary.passed} passed · {summary.failed} failed · {summary.errors} errors · {summary.skipped} skipped
          </span>
        )}
        {summary.wall_time_s != null && <span className="ml-auto font-mono text-2xs text-ash-500">{summary.wall_time_s}s · exit {run.exit_code ?? "—"}</span>}
      </div>
      {summary.exit_meaning && <p className="mt-1 text-xs text-ash-500">pytest: {summary.exit_meaning}</p>}
      {run.cases && run.cases.length > 0 && (
        <ul className="mt-3 divide-y divide-seam rounded-md border border-seam">
          {run.cases.map((c, i) => (
            <li key={i} className="px-3 py-1.5">
              <div className="flex items-center gap-2 text-[13px]">
                {c.outcome === "passed" ? <CircleCheck className="size-3.5 text-temper" aria-hidden /> : <CircleX className={cx("size-3.5", c.outcome === "skipped" ? "text-ash-500" : "text-crack")} aria-hidden />}
                <span className="font-mono text-ash-100">{c.name}</span>
                <span className="text-2xs text-ash-500">{c.outcome}</span>
                <span className="ml-auto font-mono text-2xs text-ash-500">{c.time_s.toFixed(3)}s</span>
              </div>
              {c.message && <pre className="mt-1 overflow-x-auto font-mono text-2xs whitespace-pre-wrap text-ash-300">{c.message}</pre>}
            </li>
          ))}
        </ul>
      )}
      {(run.stdout || run.stderr) && (
        <div className="mt-3">
          <Button variant="ghost" onClick={() => setShowOutput((v) => !v)}>{showOutput ? "Hide" : "Show"} raw output</Button>
          {showOutput && (
            <pre className="mt-2 max-h-80 overflow-auto rounded-md border border-seam bg-iron-950 p-2 font-mono text-2xs whitespace-pre-wrap text-ash-300">
              {run.stdout}
              {run.stderr && `\n--- stderr ---\n${run.stderr}`}
            </pre>
          )}
        </div>
      )}
      {run.command && (
        <details className="mt-2 text-2xs text-ash-500">
          <summary className="cursor-pointer">Sandbox command</summary>
          <pre className="mt-1 overflow-x-auto font-mono whitespace-pre-wrap">{run.command.join(" ")}</pre>
        </details>
      )}
    </div>
  );
}

export function GeneratedTestPanel({ result, sandboxNote }: { result: InvestigationResult; sandboxNote?: ReactNode }) {
  const testId = result.generated_test_id;
  const [test, setTest] = useState<GeneratedTest | null>(null);
  const [code, setCode] = useState(result.test_code ?? "");
  const [busy, setBusy] = useState<"save" | "run" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [startedRun, setStartedRun] = useState<TestRun | null>(null);
  const run = useTestRun(startedRun);

  useEffect(() => {
    if (!testId) return;
    api.getGeneratedTest(testId).then((t) => {
      setTest(t);
      setCode(t.code);
      // Show the latest sandbox run of this test after a reload, not "not executed yet".
      // Relies on the API listing runs newest first (ORDER BY created_at DESC, last 50 per repo).
      return api.listTestRuns(t.repo_id).then((runs) => {
        const latest = runs.find((r) => r.generated_test_id === testId);
        if (latest) setStartedRun(latest);
      });
    }).catch(() => undefined);
  }, [testId]);

  const validation = test?.validation ?? result.validation ?? {};
  const dirty = test ? code !== test.code : false;

  const save = async () => {
    if (!testId) return;
    setBusy("save");
    setError(null);
    try {
      const updated = await api.updateGeneratedTest(testId, code);
      setTest(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const execute = async () => {
    if (!testId) return;
    setBusy("run");
    setError(null);
    try {
      setStartedRun(await api.runGeneratedTest(testId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const target = result.target ?? {};
  return (
    <div>
      <SectionHeading>Target</SectionHeading>
      <p className="text-[13px] text-ash-100">
        <span className="font-mono text-steel">{target.qualified_name}</span> in <span className="font-mono">{target.path}:{target.start_line}</span>
      </p>
      <p className="mt-1 max-w-prose text-[13px] text-ash-300">{result.target_summary}</p>
      <p className="mt-1 font-mono text-2xs text-ash-500">{target.import_statement}</p>

      {result.suspected_bugs && result.suspected_bugs.length > 0 && (
        <div className="mt-4">
          <Notice tone="caution">
            <p className="mb-1 font-semibold">Possible bugs found while writing these tests</p>
            <p className="mb-1 text-xs text-ash-300">The implementation seems to contradict its documented behaviour. Tests for the documented behaviour are expected to fail until it is fixed.</p>
            <ul className="list-disc space-y-0.5 pl-5 text-[13px]">
              {result.suspected_bugs.map((bug, i) => <li key={i}>{bug}</li>)}
            </ul>
          </Notice>
        </div>
      )}

      {result.test_cases && result.test_cases.length > 0 && (
        <>
          <SectionHeading>Planned cases</SectionHeading>
          <ul className="space-y-1 text-[13px]">
            {result.test_cases.map((c) => (
              <li key={c.name} className="flex gap-3">
                <span className="w-14 shrink-0 font-mono text-2xs text-ash-500 uppercase">{c.category}</span>
                <span><span className="font-mono text-ash-100">{c.name}</span> <span className="text-ash-300">— {c.description}</span></span>
              </li>
            ))}
          </ul>
        </>
      )}

      <SectionHeading aside={<span className="font-mono text-xs text-ash-500">{result.file_name}</span>}>Generated test file</SectionHeading>
      <textarea
        value={code}
        onChange={(e) => setCode(e.target.value)}
        spellCheck={false}
        aria-label="Generated test code"
        className="h-80 w-full resize-y rounded-md border border-seam-strong bg-iron-950 p-3 font-mono text-xs leading-[1.6] text-ash-100 focus:border-steel focus:outline-none"
      />
      <div className="mt-2 space-y-1 text-xs">
        {(validation.errors ?? []).map((e: string, i: number) => <p key={i} className="flex gap-1.5 text-crack"><CircleX className="mt-0.5 size-3.5 shrink-0" aria-hidden />{e}</p>)}
        {(validation.warnings ?? []).map((w: string, i: number) => <p key={i} className="text-straw">{w}</p>)}
        {!(validation.errors ?? []).length && <p className="flex gap-1.5 text-temper"><CircleCheck className="mt-0.5 size-3.5 shrink-0" aria-hidden />Parses, defines tests, and imports only names that exist in the repository.</p>}
      </div>

      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}
      {sandboxNote && <div className="mt-3">{sandboxNote}</div>}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button icon={<Save className="size-3.5" aria-hidden />} onClick={save} disabled={!dirty} busy={busy === "save"}>Save edits</Button>
        <Button variant="primary" icon={<Play className="size-3.5" aria-hidden />} onClick={execute} busy={busy === "run" || run?.status === "running" || run?.status === "queued"} disabled={dirty || !!(validation.errors ?? []).length || !testId}>
          Run in sandbox
        </Button>
        <span className="text-xs text-ash-500">{dirty ? "Save your edits before running." : "Runs in Docker: no network, read-only repository, CPU/memory/time limits."}</span>
      </div>

      {run && <div className="mt-4"><TestRunView run={run} /></div>}
      {!run && <div className="mt-4"><Notice>Not executed yet. Results appear here only after a real sandbox run.</Notice></div>}
    </div>
  );
}
