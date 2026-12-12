import { Bug, FlaskConical, ListChecks, MessageSquareText, Play } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { Button, cx, ErrorBanner, Field, inputClass, Notice, ShortcutHint } from "../components/ui";
import { usePolling } from "../hooks/usePolling";
import { lineRange, relativeTime } from "../lib/format";
import { api, ApiError } from "../services/api";
import type { Investigation, SymbolInfo, SystemStatus, TaskType, TestRun, TreeNode } from "../types/api";
import { TestRunView, useTestRun } from "./GeneratedTestPanel";

interface ComposerProps {
  repoId: string;
  llmReady: boolean;
  llmHint?: string; // where to add the key: .env, or the desktop app's Settings (from /api/system/status)
  onStarted: (investigation: Investigation) => void;
  /** The request of an earlier run, to prefill the form for "Edit and rerun". */
  initial?: Record<string, any> | null;
  /** Shown while editing an earlier run: closes the form without starting anything. */
  onCancel?: () => void;
}

/** Ctrl+Enter (Cmd+Enter on macOS) submits the form a textarea belongs to. */
function submitOnCtrlEnter(e: KeyboardEvent<HTMLTextAreaElement>) {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    e.currentTarget.form?.requestSubmit();
  }
}

function useStart(repoId: string, onStarted: (inv: Investigation) => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const start = async (body: Record<string, unknown>) => {
    setBusy(true);
    setError(null);
    try {
      onStarted(await api.startInvestigation(repoId, body));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, start };
}

function ComposerShell({ title, icon, intro, children, error, llmReady, llmHint, onCancel }: { title: string; icon: ReactNode; intro: ReactNode; children: ReactNode; error: string | null; llmReady: boolean; llmHint?: string; onCancel?: () => void }) {
  return (
    <section className="rounded-lg border border-seam bg-iron-850 p-5">
      <div className="flex items-center gap-2 text-ash-50">
        {icon}
        <h2 className="text-[15px] font-semibold">{title}</h2>
        {onCancel && <Button variant="ghost" onClick={onCancel} className="ml-auto h-7 px-2 text-xs">Cancel</Button>}
      </div>
      <p className="mt-1 max-w-prose text-[13px] text-ash-300">{intro}</p>
      {!llmReady && (
        <div className="mt-3">
          <Notice tone="caution">
            Investigations need an LLM. {llmHint ?? <>Add <code className="font-mono text-steel">GEMINI_API_KEY</code> to <code className="font-mono">.env</code> (see <code className="font-mono">.env.example</code>) and restart the backend. Search and repository browsing work without it.</>}
          </Notice>
        </div>
      )}
      {error && <div className="mt-3"><ErrorBanner title="Could not start" message={error} /></div>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

// Symbols that make good example subjects: not tests, docs, examples or build scripts, not private.
const NOT_EXAMPLE_PATH = /(^|\/)(tests?|testing|docs?|examples?|scripts?)\/|(^|\/)test_|_test\.|(^|\/)(conftest|setup|noxfile|fabfile|manage)\.py$/i;
const goodSubject = (s: SymbolInfo) => !NOT_EXAMPLE_PATH.test(s.path ?? "") && !s.name.startsWith("_") && s.name.length >= 4;

/**
 * Example questions built from this repository's own index (a real class and a real function), so a
 * suggestion never names code that is not there. No suggestions when the index has no good subject.
 */
function useRepoExamples(repoId: string): string[] {
  const classes = usePolling(() => api.symbols(repoId, "", "class"), null, [repoId]);
  const functions = usePolling(() => api.symbols(repoId, "", "function"), null, [repoId]);
  return useMemo(() => {
    const cls = classes.data?.find(goodSubject);
    const fns = functions.data?.filter(goodSubject) ?? [];
    const fn = fns.find((f) => f.name.length >= 8) ?? fns[0];
    return [
      cls && `What is ${cls.name} responsible for, and where is it used?`,
      fn && `Which files would be affected if ${fn.name} changes?`,
    ].filter((q): q is string => !!q);
  }, [classes.data, functions.data]);
}

export function AskComposer({ repoId, llmReady, llmHint, onStarted, initial, onCancel }: ComposerProps) {
  const [question, setQuestion] = useState<string>(initial?.question ?? "");
  const { busy, error, start } = useStart(repoId, onStarted);
  const examples = useRepoExamples(repoId);
  const ready = llmReady && question.trim().length >= 3;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready && !busy) void start({ task_type: "ask", question });
  };
  return (
    <ComposerShell title="Ask about the repository" icon={<MessageSquareText className="size-4" aria-hidden />} intro="Answers are drafted only from retrieved code and verified claim by claim; anything FORGE cannot support is flagged." error={error} llmReady={llmReady} llmHint={llmHint} onCancel={onCancel}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <Field label="Question" htmlFor="ask-question">
          <textarea id="ask-question" value={question} onChange={(e) => setQuestion(e.target.value)} onKeyDown={submitOnCtrlEnter} rows={3} className={inputClass} placeholder="Ask about this repository's code" maxLength={4000} />
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" icon={<Play className="size-3.5" aria-hidden />} busy={busy} disabled={!ready}>Investigate</Button>
          <ShortcutHint keys={["Ctrl", "Enter"]} />
        </div>
        {examples.length > 0 && !question && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-ash-500">Try, from this repository:</span>
            {examples.map((example) => (
              <button key={example} type="button" onClick={() => setQuestion(example)} className="rounded border border-seam px-2 py-1 text-xs text-ash-300 transition-colors duration-150 hover:border-ash-500 hover:text-ash-50">{example}</button>
            ))}
          </div>
        )}
      </form>
    </ComposerShell>
  );
}

export function DebugComposer({ repoId, llmReady, llmHint, onStarted, initial, onCancel }: ComposerProps) {
  const [description, setDescription] = useState<string>(initial?.description ?? "");
  const [errorText, setErrorText] = useState<string>(initial?.error_text ?? "");
  const { busy, error, start } = useStart(repoId, onStarted);
  const ready = llmReady && description.trim().length >= 3;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready && !busy) void start({ task_type: "debug", description, error_text: errorText.trim() || null });
  };
  return (
    <ComposerShell title="Investigate a bug" icon={<Bug className="size-4" aria-hidden />} intro="Paste the stack trace if you have one: FORGE maps its frames to repository files before planning, proposes a fix as a verified diff, and never changes your files." error={error} llmReady={llmReady} llmHint={llmHint} onCancel={onCancel}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <Field label="What goes wrong" htmlFor="debug-description">
          <textarea id="debug-description" value={description} onChange={(e) => setDescription(e.target.value)} onKeyDown={submitOnCtrlEnter} rows={3} className={inputClass} placeholder="What happens, and what you expected instead" maxLength={8000} />
        </Field>
        <Field label="Error message or stack trace (optional)" htmlFor="debug-trace">
          <textarea id="debug-trace" value={errorText} onChange={(e) => setErrorText(e.target.value)} onKeyDown={submitOnCtrlEnter} rows={7} spellCheck={false} className={cx(inputClass, "font-mono text-xs")} placeholder="Paste the traceback or error output" maxLength={30000} />
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" icon={<Play className="size-3.5" aria-hidden />} busy={busy} disabled={!ready}>Diagnose</Button>
          <ShortcutHint keys={["Ctrl", "Enter"]} />
        </div>
      </form>
    </ComposerShell>
  );
}

function flattenFiles(node: TreeNode | null, out: string[] = []): string[] {
  if (!node) return out;
  if (node.type === "file") out.push(node.path);
  node.children?.forEach((child) => flattenFiles(child, out));
  return out;
}

export function ReviewComposer({ repoId, llmReady, llmHint, onStarted, initial, onCancel }: ComposerProps) {
  const [mode, setMode] = useState<"file" | "snippet">(initial?.code ? "snippet" : "file");
  const [path, setPath] = useState<string>(initial?.path ?? "");
  const [startLine, setStartLine] = useState<string>(initial?.start_line != null ? String(initial.start_line) : "");
  const [endLine, setEndLine] = useState<string>(initial?.end_line != null ? String(initial.end_line) : "");
  const [code, setCode] = useState<string>(initial?.code ?? "");
  const [language, setLanguage] = useState<string>(initial?.language ?? "python");
  const [focus, setFocus] = useState<string>(initial?.focus ?? "");
  const tree = usePolling(() => api.tree(repoId), null, [repoId]);
  const files = useMemo(() => flattenFiles(tree.data), [tree.data]);
  const { busy, error, start } = useStart(repoId, onStarted);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const body: Record<string, unknown> = { task_type: "review", focus: focus.trim() || null };
    if (mode === "file") {
      Object.assign(body, { path, start_line: startLine ? Number(startLine) : null, end_line: endLine ? Number(endLine) : null });
    } else {
      Object.assign(body, { code, language });
    }
    void start(body);
  };
  const ready = mode === "file" ? files.includes(path) : code.trim().length > 0;
  const submitIfReady = (e: FormEvent) => (llmReady && ready && !busy ? submit(e) : e.preventDefault());

  return (
    <ComposerShell title="Review code" icon={<ListChecks className="size-4" aria-hidden />} intro="Python files also get deterministic AST checks. Findings are confirmed only when the quoted code is really at the cited lines and the verifier agrees." error={error} llmReady={llmReady} llmHint={llmHint} onCancel={onCancel}>
      <form onSubmit={submitIfReady} className="flex flex-col gap-3">
        <div role="radiogroup" aria-label="What to review" className="inline-flex self-start rounded-md border border-seam-strong p-0.5">
          {(["file", "snippet"] as const).map((m) => (
            <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)} className={cx("rounded px-3 py-1 text-xs transition-colors duration-150", mode === m ? "bg-iron-700 text-ash-50" : "text-ash-300 hover:text-ash-50")}>
              {m === "file" ? "Indexed file" : "Pasted snippet"}
            </button>
          ))}
        </div>
        {mode === "file" ? (
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_6rem_6rem]">
            <Field label="File" htmlFor="review-path" hint={path && !files.includes(path) ? "Pick a file from the indexed list." : undefined}>
              <input id="review-path" spellCheck={false} list="review-files" value={path} onChange={(e) => setPath(e.target.value)} className={cx(inputClass, "font-mono")} placeholder="Start typing to pick an indexed file" />
              <datalist id="review-files">{files.map((f) => <option key={f} value={f} />)}</datalist>
            </Field>
            <Field label="From line" htmlFor="review-start"><input id="review-start" inputMode="numeric" value={startLine} onChange={(e) => setStartLine(e.target.value.replace(/\D/g, ""))} className={inputClass} placeholder="1" /></Field>
            <Field label="To line" htmlFor="review-end"><input id="review-end" inputMode="numeric" value={endLine} onChange={(e) => setEndLine(e.target.value.replace(/\D/g, ""))} className={inputClass} placeholder="end" /></Field>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_10rem]">
            <Field label="Code" htmlFor="review-code">
              <textarea id="review-code" value={code} onChange={(e) => setCode(e.target.value)} onKeyDown={submitOnCtrlEnter} rows={10} spellCheck={false} className={cx(inputClass, "font-mono text-xs")} maxLength={40000} />
            </Field>
            <Field label="Language" htmlFor="review-lang">
              <select id="review-lang" value={language} onChange={(e) => setLanguage(e.target.value)} className={inputClass}>
                <option value="python">Python</option>
                <option value="javascript">JavaScript</option>
                <option value="typescript">TypeScript</option>
                <option value="unknown">Other</option>
              </select>
            </Field>
          </div>
        )}
        <Field label="Focus (optional)" htmlFor="review-focus">
          <input id="review-focus" value={focus} onChange={(e) => setFocus(e.target.value)} className={inputClass} placeholder="error handling, security, performance…" maxLength={1000} />
        </Field>
        <Button type="submit" variant="primary" icon={<Play className="size-3.5" aria-hidden />} busy={busy} disabled={!llmReady || !ready} className="self-start">Review</Button>
      </form>
    </ComposerShell>
  );
}

export function TestGenComposer({ repoId, llmReady, llmHint, onStarted, initial, onCancel }: ComposerProps) {
  const [query, setQuery] = useState<string>(initial?.symbol_name ?? "");
  const [results, setResults] = useState<SymbolInfo[]>([]);
  const [selected, setSelected] = useState<SymbolInfo | null>(null);
  const [instructions, setInstructions] = useState<string>(initial?.instructions ?? "");
  const { busy, error, start } = useStart(repoId, onStarted);

  useEffect(() => {
    const handle = window.setTimeout(() => {
      api
        .symbols(repoId, query)
        .then((rows) => {
          const usable = rows.filter((r) => r.language === "python" && ["function", "method", "class"].includes(r.kind));
          setResults(usable);
          // Editing an earlier run: reselect its target once it shows up in the list.
          if (initial?.symbol_id != null) setSelected((current) => current ?? usable.find((r) => r.id === initial.symbol_id) ?? null);
        })
        .catch(() => setResults([]));
    }, 200);
    return () => window.clearTimeout(handle);
  }, [repoId, query, initial?.symbol_id]);

  return (
    <ComposerShell title="Generate unit tests" icon={<FlaskConical className="size-4" aria-hidden />} intro="Pick a Python function, method or class. FORGE generates a pytest file, validates it against the real code, and runs it only when you click Run — inside the Docker sandbox." error={error} llmReady={llmReady} llmHint={llmHint} onCancel={onCancel}>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="flex flex-col gap-2">
            <Field label="Find a symbol" htmlFor="symbol-query">
              <input id="symbol-query" spellCheck={false} value={query} onChange={(e) => setQuery(e.target.value)} className={cx(inputClass, "font-mono")} placeholder="Type part of a name" />
            </Field>
            <ul className="max-h-56 overflow-y-auto rounded-md border border-seam" aria-label="Matching symbols">
              {results.length === 0 && <li className="px-3 py-2 text-xs text-ash-500">No Python functions, methods or classes match.</li>}
              {results.map((s) => (
                <li key={s.id}>
                  <button type="button" onClick={() => setSelected(s)} aria-pressed={selected?.id === s.id} className={cx("flex w-full flex-col px-3 py-1.5 text-left transition-colors duration-150", selected?.id === s.id ? "bg-iron-750" : "hover:bg-iron-800")}>
                    <span className="font-mono text-xs text-ash-100">{s.qualified_name} <span className="text-ash-500">{s.kind}</span></span>
                    <span className="truncate font-mono text-2xs text-ash-500">{s.path}:{s.start_line}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div className="flex flex-col gap-3">
            <div className="rounded-md border border-seam p-3 text-xs">
              {selected ? (
                <>
                  <p className="font-mono text-[13px] text-ash-50">{selected.qualified_name}</p>
                  <p className="mt-1 font-mono text-ash-500">{selected.signature}</p>
                  <p className="mt-1 font-mono text-ash-500">{selected.path}:{lineRange(selected.start_line, selected.end_line)}</p>
                </>
              ) : (
                <p className="text-ash-500">No target selected.</p>
              )}
            </div>
            <Field label="Extra instructions (optional)" htmlFor="testgen-instructions">
              <input id="testgen-instructions" value={instructions} onChange={(e) => setInstructions(e.target.value)} className={inputClass} placeholder="cover invalid input" maxLength={1000} />
            </Field>
            <Button variant="primary" icon={<Play className="size-3.5" aria-hidden />} busy={busy} disabled={!llmReady || !selected} className="self-start" onClick={() => selected && void start({ task_type: "testgen", symbol_id: selected.id, instructions: instructions.trim() || null })}>
              Generate tests
            </Button>
          </div>
        </div>
    </ComposerShell>
  );
}

export function SandboxNotice({ status }: { status: SystemStatus | null }) {
  const sandbox = status?.sandbox;
  if (!sandbox || (sandbox.available && sandbox.runner_image_present)) return null;
  return (
    <Notice tone="caution">
      {!sandbox.available && sandbox.hint ? (
        <>{sandbox.hint}</>
      ) : !sandbox.available ? (
        <>Docker is not available ({sandbox.error}). Test execution only runs inside a Docker container, so it is disabled until Docker Desktop is installed and running.</>
      ) : (
        <>The sandbox image <code className="font-mono">{sandbox.runner_image}</code> is not built. From the project root run: <code className="font-mono text-steel">{sandbox.build_command}</code></>
      )}
    </Notice>
  );
}

export function ExistingTestsPanel({ repoId, status }: { repoId: string; status: SystemStatus | null }) {
  const [path, setPath] = useState("tests");
  const [busy, setBusy] = useState<"run" | "prepare" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<TestRun | null>(null);
  const runs = usePolling(() => api.listTestRuns(repoId), 4000, [repoId]);
  const run = useTestRun(selectedRun);
  const sandboxReady = !!status?.sandbox.available && !!status?.sandbox.runner_image_present;

  const act = async (kind: "run" | "prepare") => {
    setBusy(kind);
    setError(null);
    try {
      setSelectedRun(kind === "run" ? await api.runExistingTests(repoId, path) : await api.prepareSandbox(repoId));
      void runs.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="rounded-lg border border-seam bg-iron-850 p-5">
      <h2 className="text-[15px] font-semibold text-ash-50">Sandbox</h2>
      <p className="mt-1 max-w-prose text-[13px] text-ash-300">Run the repository's own tests in the same isolated container. Dependencies are optional: installing them is the only step that uses the network, and only pre-built wheels from PyPI are accepted.</p>
      <div className="mt-3"><SandboxNotice status={status} /></div>
      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <Field label="Test file or directory" htmlFor="existing-path">
          <input id="existing-path" spellCheck={false} value={path} onChange={(e) => setPath(e.target.value)} className={cx(inputClass, "w-64 font-mono")} />
        </Field>
        <Button icon={<Play className="size-3.5" aria-hidden />} onClick={() => act("run")} busy={busy === "run"} disabled={!sandboxReady || !path.trim()}>Run existing tests</Button>
        <Button onClick={() => act("prepare")} busy={busy === "prepare"} disabled={!sandboxReady}>Install dependencies (network)</Button>
      </div>
      {run && <div className="mt-4"><TestRunView run={run} /></div>}
      {runs.data && runs.data.length > 0 && (
        <table className="mt-4 w-full text-xs">
          <thead className="text-left text-ash-500"><tr><th className="py-1 font-semibold">When</th><th className="font-semibold">Kind</th><th className="font-semibold">Target</th><th className="font-semibold">Status</th></tr></thead>
          <tbody>
            {runs.data.slice(0, 8).map((r) => (
              <tr key={r.id} className="cursor-pointer border-t border-seam hover:bg-iron-800" onClick={() => setSelectedRun(r)}>
                <td className="py-1 text-ash-300">{relativeTime(r.created_at)}</td>
                <td className="text-ash-300">{r.kind}</td>
                <td className="font-mono text-ash-100">{r.target}</td>
                <td className="text-ash-100">{r.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export type { TaskType };
