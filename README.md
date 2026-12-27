# FORGE — Agentic Software Engineering Assistant

[![CI](https://github.com/SYzelphar/FORGE/actions/workflows/ci.yml/badge.svg)](https://github.com/SYzelphar/FORGE/actions/workflows/ci.yml)

FORGE understands an unfamiliar repository and helps you investigate it: it indexes the code with
Tree-sitter, retrieves with a measured mix of dense (FAISS + bge-small) and keyword (BM25) search, and runs a
bounded LangGraph investigation whose every claim is checked against the real source before you see it.
It answers questions, diagnoses bugs from stack traces (with fixes as verified diffs, never applied
automatically), reviews code (confirmed problems vs potential risks), and generates unit tests that run
only inside a Docker sandbox and only when you approve. It works with a Gemini, OpenAI or Anthropic API key.

* **Try it on Windows:** download the installer from [Releases](https://github.com/SYzelphar/FORGE/releases/latest) (190 MB) and follow the
  [user guide](docs/FORGE_User_Guide.pdf).
* Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · Decisions (33 ADRs): [`docs/DECISIONS.md`](docs/DECISIONS.md) ·
  Evaluation: [`docs/EVALUATION.md`](docs/EVALUATION.md) · Dependencies: [`docs/DEPENDENCIES.md`](docs/DEPENDENCIES.md)

## What it looks like

These are real runs (`gemini-3.7-flash`) on `psf/requests`, on a copy of it with one bug from the debugging benchmark, and on
ShopApp, a small test fixture with planted bugs.

![Overview: the repository as a map, with files grouped by folder, sized by how much depends on them and coloured by kind](docs/images/code-map.png)

**Overview.** Every repository opens as a map of its files and what imports what, built from the index. While
an investigation runs, the same map shows which files FORGE is reading, and any finished run can be replayed.

![Ask: an answer citing evidence ids, judged claim by claim, with the cited code open beside it](docs/images/ask-verified-answer.png)

**Ask.** The answer cites evidence ids, and every claim is checked against the code it cites. Confidence is
computed from those checks, not self-reported. The agent-activity line shows each step as it runs, and
clicking a citation opens the exact lines.

<table>
<tr>
<td width="50%"><img src="docs/images/debug-verified-diff.png" alt="Debug: a ranked root cause and a verified diff, not applied to the repository"></td>
<td width="50%"><img src="docs/images/search-playground.png" alt="Search: the router's decision, each stage's timing and each hit's scores"></td>
</tr>
<tr>
<td><b>Debug.</b> Stack frames are mapped to files before any LLM call. The result is a ranked root cause, and a fix as a diff that FORGE computed and checked against the real file. It is never applied for you.</td>
<td><b>Search.</b> The exact retrieval the agent uses, without the LLM: the router's decision, each stage's timing (including code-first) and each hit's scores.</td>
</tr>
<tr>
<td width="50%"><img src="docs/images/review-findings.png" alt="Review: confirmed problems, most serious first, each with the quoted lines"></td>
<td width="50%"><img src="docs/images/run-replay.png" alt="Replay: a finished run played back on the code map, with the step list beside it"></td>
</tr>
<tr>
<td><b>Review.</b> Confirmed problems are proven by a rule, or quoted from the exact lines and judged supported. Anything that depends on unseen context is listed separately as a risk.</td>
<td><b>Replay.</b> A finished run played back from its stored events. Every mark on the map comes from a location a tool really returned.</td>
</tr>
</table>

## Status (what is verified, honestly)

| Capability | Status |
|---|---|
| Ingestion (ZIP / Git), filtering, Tree-sitter parsing, chunking, FAISS + BM25 indexing | ✅ verified (psf/requests: 88 files → 694 chunks in 37.5 s on CPU) |
| Retrieval: semantic / keyword / hybrid / hybrid+rerank / auto | ✅ measured on 40 labelled questions plus a 34-question held-out set on a second repository (auto: MRR@10 0.883 / 0.865 held-out; EVALUATION §3–4b) |
| LangGraph workflow, tool validation, verification, debugging diffs, review classification, test validation | ✅ verified by 193 automated tests (scripted LLM double) and in the UI |
| Live Gemini answers | ✅ verified with one real investigation (`gemini-3.7-flash`: high confidence, 6/6 claims supported) — a smoke test, not an evaluation |
| OpenAI and Anthropic | ⚠️ tested with their real SDKs against a fake server, and both live services refuse a made-up key as expected; **no real answer seen yet**, and answer quality is not measured (ADR-033) |
| Docker sandbox execution | ✅ verified live (Docker Desktop 29.10.1): 10/10 escape attempts blocked, timeout kill, generated and existing tests run end to end (`scripts/verify_sandbox.py`, EVALUATION §8) |
| Answer-quality evaluation | ✅ two runs on 13 questions (`gemini-3.7-flash`): the direct-RAG baseline and the workflow both grounded 10/10 answers and declined 3/3 unanswerable ones, so the workflow does **not** beat the baseline on lookup questions. After v1 showed it cost 1.4× the tokens, a fast path brought it to the baseline's cost with its verifier kept (EVALUATION §7, ADR-025) |
| Debugging evaluation | ✅ 10 bugs injected into `requests`, each with a real failing test: the workflow's fix made the test pass in the sandbox for **9/10**, the direct-RAG baseline for 4/10 (5 wins, 0 losses), and neither proposed a wrong fix; it costs 3.4 LLM calls vs 1 (EVALUATION §7b) |

## Quick start (Docker Compose)

Needs Docker Desktop, or Docker Engine with Compose 2.24+.

```powershell
Copy-Item .env.example .env   # optional: set your provider and API key for investigations
docker compose up --build
```

Open <http://127.0.0.1:8000>.
* **First start:** it downloads the two retrieval models (about 1.2 GB) into the `forge-models` volume.
* **Persistence:** repositories, indexes and history are kept in the `forge-data` volume.
* **Network:** the port is published on `127.0.0.1` only, because FORGE has no login.
* **Stopping:** `docker compose down` keeps the volumes; `docker compose down -v` deletes them.

**Running tests is off in this mode**, and FORGE says so instead of running code anywhere else. To turn
it on:

```powershell
docker build -t forge-runner:py312 -f docker/runner.Dockerfile docker
docker compose -f compose.yaml -f compose.sandbox.yaml up --build
```

> **Read first:** this mounts the host's Docker socket into the FORGE container. That gives the container
> control of the host's Docker, which is effectively administrator access to the machine. FORGE only ever
> starts its locked-down sandbox image, but the socket widens what a bug in FORGE could do. Leave it off
> unless you need test execution (ADR-026). On Linux, set `DOCKER_SOCKET_GID` to the socket's group id.

## Desktop app (Windows)

`desktop/` packages FORGE as a Windows app, like a normal installed program (ADR-029):
* an Electron window around FORGE's own UI;
* the backend frozen with PyInstaller (no Python needed, and no PyTorch: the models run on ONNX Runtime);
* the AI provider (Gemini, OpenAI or Anthropic) chosen in **FORGE > Settings**, its key stored encrypted by Windows;
* the models (about 1.2 GB) downloaded on first use;
* test execution, if Docker Desktop is installed.

Each launch picks a random port and a random token that only the app's window holds, so no other program or
browser tab can use its backend.

**Download:** `FORGE.Setup.0.3.0.exe` (190 MB) from the [latest release](https://github.com/SYzelphar/FORGE/releases/latest);
the release notes give its SHA-256. To build the installer yourself:

```powershell
python -m venv .venv-build                     # clean environment: nothing extra gets bundled
.venv-build\Scripts\python.exe -m pip install -r backend\requirements-build.txt
cd frontend; npm ci; npm run build; cd ..
cd backend; ..\.venv-build\Scripts\pyinstaller forge-backend.spec --noconfirm; cd ..
cd desktop; npm ci; npm run dist               # -> desktop\release\FORGE Setup 0.3.0.exe
```

The installer is not code-signed, so Windows SmartScreen warns on first run. The
[user guide](docs/FORGE_User_Guide.pdf) (8 pages) walks through installing and using the app; rebuild it with
`scripts/generate_user_guide.py` (needs reportlab).

The sections below run FORGE directly on your machine, for development.

## Requirements

* **Python 3.12+** (built and tested on 3.14.6), **Node.js 20+** (built with 26.14 LTS), **Git**.
* ~1.2 GB disk for models: the official ONNX exports of `BAAI/bge-small-en-v1.5` (126 MB) and
  `BAAI/bge-reranker-base` (1.06 GB), pinned revisions, downloaded from Hugging Face on first use. They run
  on ONNX Runtime, so PyTorch is not needed (ADR-028).
* Optional: an **API key** from Gemini, OpenAI or Anthropic (investigations), **Docker Desktop** (test execution).

## Setup (PowerShell, from the repository root)

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
cd frontend; npm install; cd ..
Copy-Item .env.example .env   # then edit .env: FORGE_LLM_PROVIDER and that provider's key (optional)
```

Optional PyTorch runtime (for a CUDA GPU, or to rerun `scripts/check_onnx_parity.py`): install torch 2.15
(CPU or CUDA build), then `pip install -r backend\requirements-torch.txt`, and set `FORGE_MODEL_RUNTIME=torch`
(plus `FORGE_DEVICE=cuda` for a GPU). Both runtimes give identical retrieval results (EVALUATION §3c).

## Run

Two terminals:

```powershell
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

```powershell
cd frontend; npm run dev
```

Open <http://localhost:5173>. The Vite dev server proxies `/api` to port 8000. API docs: <http://127.0.0.1:8000/docs>.

If `node` is not on PATH (portable install), use
`& "$env:LOCALAPPDATA\Programs\node-v26.14.0-win-x64\npm.cmd" run dev`.

### Using it

1. **New repository** → upload a `.zip` or paste an `https://github.com/...` URL. Watch indexing progress on
   the Overview tab (stats, skipped files and why, timings, file browser).
2. **Search**: compare retrieval modes on any query, with every stage's score and timing.
3. **Ask / Debug / Review / Tests** (need an API key): follow the live heat line and event log on the
   right, or press **Stop**; click any `[E3]` citation to open the cited code in *Evidence*.
4. **History**: every investigation with its trace, evidence, verification results and token usage.

### Docker sandbox (optional, for running tests)

```powershell
docker build -t forge-runner:py312 -f docker/runner.Dockerfile docker
```

Without Docker, FORGE refuses to execute code (it never falls back to running repository code on the host).
To check the isolation on your machine (escape attempts, timeout kill, and a control run without hardening):

```powershell
backend\.venv\Scripts\python.exe scripts\verify_sandbox.py --control
```

## Tests and evaluation

```powershell
backend\.venv\Scripts\python.exe -m pytest backend -q                                   # backend tests
cd frontend; npm run build; cd ..                                                       # type-check + production build
backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --reindex --tag baseline # retrieval evaluation
backend\.venv\Scripts\python.exe scripts\check_llm.py                                   # verify the provider and API key
backend\.venv\Scripts\python.exe scripts\evaluate_answers.py --limit 10                 # answer evaluation (needs key; resumable)
backend\.venv\Scripts\python.exe scripts\evaluate_debugging.py --prepare               # debugging benchmark: build + validate (needs Docker)
backend\.venv\Scripts\python.exe scripts\evaluate_debugging.py --workers 3             # debugging evaluation (needs Docker + key; resumable)
backend\.venv\Scripts\python.exe scripts\index_repository.py --zip path\to\repo.zip --name myrepo
```

## Configuration

All settings are environment variables (or `.env`), documented in [`.env.example`](.env.example):
LLM model and key, local models and device, data directory, ingestion limits and Git host allowlist,
agent round and tool limits, sandbox image and resource limits, CORS origins.

## Project structure

```
backend/app/   api · core · models (SQLite) · schemas · services · ingestion · parsing · retrieval
               agents (LangGraph + tasks) · tools · llm · execution · evaluation
backend/tests/ 194 tests (1 skipped on Windows without symlink rights) + fixtures/sample_repo (ShopApp, a tiny repo with planted bugs and an injection line)
frontend/src/  components · views · hooks · services · types · lib
scripts/       index_repository · evaluate_retrieval · analyze_retrieval_results · evaluate_answers · evaluate_debugging · check_llm · verify_sandbox
docs/          ARCHITECTURE · DECISIONS · EVALUATION · DEPENDENCIES · HANDOVER · eval/ (saved results) · images/ (README screenshots)
docker/        runner.Dockerfile (sandbox image)
Dockerfile, compose.yaml, compose.sandbox.yaml   app image and one-command launch (sandbox opt-in)
desktop/       Electron shell for the Windows app; backend/forge-backend.spec freezes the backend
.github/       CI: backend tests + frontend build on every push
data/          runtime data (git-ignored): forge.db, repositories, indexes, sandbox
```

## Security model (short)

Uploaded archives and URLs, repository text and repository code are all untrusted. Zip-slip, symlinks and
zip bombs are rejected; Git URLs are https-only on allowlisted hosts with dangerous transports disabled;
repository text is fenced as data for the LLM; the LLM can only *request* six read-only tools, each validated
by the backend; tests run only in Docker with no network, read-only mounts and resource limits. The API
answers only requests addressed to this machine, and refuses state-changing requests sent by other websites
(DNS rebinding and cross-site form posts, ADR-027). Details and
remaining limitations: [`docs/ARCHITECTURE.md` §8](docs/ARCHITECTURE.md).

## License

Copyright (c) 2026 Shlok Salgaonkar. FORGE is source-available under the
[PolyForm Strict License 1.0.0](LICENSE): you may use it for any non-commercial purpose (personal use,
study, research, trying it out), but you may not distribute it, change it or build new works from it.
For any other use, ask the author. Third-party libraries, and third-party code used in the evaluation
datasets, keep their own licenses.
