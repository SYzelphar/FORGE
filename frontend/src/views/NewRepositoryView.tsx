import { GitBranch, Upload } from "lucide-react";
import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { Button, ErrorBanner, Field, inputClass } from "../components/ui";
import { api, ApiError } from "../services/api";
import type { Repository, SystemStatus } from "../types/api";

export function NewRepositoryView({ status, onCreated }: { status: SystemStatus | null; onCreated: (repo: Repository) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [zipName, setZipName] = useState("");
  const [url, setUrl] = useState("");
  const [branch, setBranch] = useState("");
  const [gitName, setGitName] = useState("");
  const [busy, setBusy] = useState<"zip" | "git" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const limits = status?.limits;

  const submit = async (kind: "zip" | "git", event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(kind);
    try {
      const repo = kind === "zip" ? await api.uploadRepository(file as File, zipName) : await api.addGitRepository(url.trim(), branch.trim(), gitName.trim());
      onCreated(repo);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped) setFile(dropped);
  };

  return (
    <div className="mx-auto w-full max-w-4xl px-6 py-8">
      <h1 className="text-xl font-semibold text-ash-50">Add a repository</h1>
      <p className="mt-1 max-w-prose text-[13px] text-ash-300">
        FORGE copies the source, skips dependencies, build output and anything in <code className="font-mono text-steel">.gitignore</code>, parses the code
        with Tree-sitter and builds a semantic and a keyword index. Repository content is treated as untrusted and never executed during indexing.
      </p>

      {error && (
        <div className="mt-5">
          <ErrorBanner title="The repository was not added" message={error} />
        </div>
      )}

      <div className="mt-6 grid gap-5 md:grid-cols-2">
        <form onSubmit={(e) => submit("zip", e)} className="flex flex-col gap-4 rounded-lg border border-seam bg-iron-850 p-5">
          <div className="flex items-center gap-2 text-ash-50">
            <Upload className="size-4" aria-hidden />
            <h2 className="text-[15px] font-semibold">Upload a ZIP</h2>
          </div>
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={`flex flex-col items-start gap-2 rounded-md border border-dashed p-4 transition-colors duration-150 ${dragging ? "border-steel bg-iron-800" : "border-seam-strong"}`}
          >
            <input ref={fileInput} type="file" accept=".zip,application/zip" className="sr-only" id="zip-file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <Button type="button" onClick={() => fileInput.current?.click()}>
              Choose archive
            </Button>
            <p className="text-xs text-ash-300">{file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB` : "or drop a .zip here"}</p>
          </div>
          <Field label="Display name (optional)" htmlFor="zip-name">
            <input id="zip-name" className={inputClass} value={zipName} onChange={(e) => setZipName(e.target.value)} placeholder="Defaults to the archive name" maxLength={80} />
          </Field>
          <p className="text-xs text-ash-500">
            Limits: {limits ? `${limits.max_upload_mb} MB upload, ${limits.max_repo_mb} MB extracted, ${limits.max_files} files` : "loading…"}. Zip-slip paths, symlinks and zip bombs are rejected.
          </p>
          <Button type="submit" variant="primary" disabled={!file} busy={busy === "zip"} className="self-start">
            Upload and index
          </Button>
        </form>

        <form onSubmit={(e) => submit("git", e)} className="flex flex-col gap-4 rounded-lg border border-seam bg-iron-850 p-5">
          <div className="flex items-center gap-2 text-ash-50">
            <GitBranch className="size-4" aria-hidden />
            <h2 className="text-[15px] font-semibold">Clone from Git</h2>
          </div>
          <Field label="Repository URL" htmlFor="git-url" hint={limits ? `https only; allowed hosts: ${(limits.git_allowed_hosts as string[]).join(", ")}` : undefined}>
            <input id="git-url" className={inputClass} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/psf/requests" required type="url" />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Branch (optional)" htmlFor="git-branch">
              <input id="git-branch" className={inputClass} value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="default branch" />
            </Field>
            <Field label="Display name (optional)" htmlFor="git-name">
              <input id="git-name" className={inputClass} value={gitName} onChange={(e) => setGitName(e.target.value)} placeholder="from URL" maxLength={80} />
            </Field>
          </div>
          <p className="text-xs text-ash-500">Shallow clone, no submodules, no LFS downloads, redirects not followed.</p>
          <Button type="submit" variant="primary" disabled={!url.trim()} busy={busy === "git"} className="mt-auto self-start">
            Clone and index
          </Button>
        </form>
      </div>
    </div>
  );
}
