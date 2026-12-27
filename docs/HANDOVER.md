# Handover

## 2026-12-28 (0.3.0)
- **Done:** Stop button (ADR-032): ends a run at once and discards the late answer. OpenAI and Anthropic keys beside Gemini (ADR-033), chosen in Settings, one encrypted key per provider, optional model. Two new dependencies: `openai`, `anthropic`. `scripts/check_gemini.py` is now `check_llm.py`.
- **Fixed (2026-12-28):** an empty window on some PCs, reported for 0.2.0. The backend took file types from the Windows registry; where `.js` is `text/plain` there, the window refuses to run the UI. `main.py` now sets the UI's types itself. Reproduced with the released 0.2.0 app; not yet confirmed on the reporter's PC.
- **Checked:** 193 tests; packaged app 14/14 and with `.js` forced to `text/plain`; earlier also a key saved by 0.2.0 and two real Gemini runs, one of them stopped.
- **Broken / risky:** no real answer from OpenAI or Anthropic seen yet (no key here): only a fake server, and both live services refusing a made-up key. Answer quality on them is unmeasured.
- **Next:** confirm the empty-window fix on the reporter's PC; one real run per new provider; then URL routes.
- **Do not touch:** dataset labels and `debug_requests_v2_32_3/{cases,built}.json`; `.env`; saved results in `docs/eval/`.

## 2026-12-23 (release)
- **Done:** FORGE v0.2.0 published on GitHub Releases (tag at `bbd0c43`), marked latest. Asset `FORGE.Setup.0.2.0.exe`, 180 MB; GitHub's sha256 digest `8512bed5…740cb7f` matches the locally tested build (14/14 desktop checks).
- **Not tested:** installing 0.2.0 over an existing 0.1.0; running tests in the Docker sandbox from this build.
- **Next:** URL routes and a Stop button for running investigations.

## 2026-12-23
- **Done:** v0.2.0 prepared: README screenshots, user guide and Windows installer now show the interactive UI. Debug and Review tried with real runs; what they showed is fixed: exception names without an `Error` suffix, code spans in findings, most serious finding first, the frame table's width, the map's fit in short windows.
- **Also done:** Gemini timeouts: retried with low thinking and shown in Agent activity (ADR-011 update). The page is served with `no-cache`, so a browser cannot keep the old UI after an update.
- **Broken / risky:** the debugging benchmark was not re-run after the parser and retry changes (EVALUATION §7b); the low-thinking retry was checked on one request only.
- **Next:** publish v0.2.0 as a GitHub Release (notes in `desktop/release/RELEASE_NOTES_v0.2.0.md`, not tracked); URL routes and a Stop button for running investigations.
- **Do not touch:** dataset labels and `debug_requests_v2_32_3/{cases,built}.json`; `.env`; saved results in `docs/eval/`.

## 2026-12-22
- **Done:** interactive UI (ADR-030): code map on Overview, live runs and replays on the same map, Ctrl+K palette, citation previews, arrow-key and Alt+1..7 tabs, view transitions. New endpoint `/graph` with tests. No new dependencies.
- **Also done:** colour system (ADR-031): one colour per kind of file, sea green for done, syntax colour in code.
- **Not yet:** README screenshots, the user guide and the published v0.1.0 installer still show the previous UI. The desktop backend must be refrozen, because the map needs the new endpoint.
- **Next:** those three as v0.2.0; URL routes and a Stop button for running investigations.

## 2026-12-12 (release)
- **Done:** FORGE v0.1.0 published on GitHub Releases (tag at `54413f8`). Asset `FORGE.Setup.0.1.0.exe` (GitHub turns spaces into dots), 180 MB; GitHub's sha256 digest `f4119599…bf6ce1` matches the locally tested build. README links the latest release (top and desktop section); the guide's first step names the downloaded file.
- **Next:** code signing would remove the SmartScreen warning; a new version means a new tag and release (no auto-update).

## 2026-12-12 (licence)
- **Done:** FORGE licensed under PolyForm Strict 1.0.0 (`LICENSE`, official text plus the owner's Required Notice): non-commercial use allowed; distribution, changes and derivative works not. Installer shows the licence page (`desktop/build/license.txt`); FORGE.exe and the setup carry the owner's copyright; the Settings window and the guide cover say so. Installer rebuilt (189 MB), 11/11 desktop checks, secret scan clean.
- **Next:** publish the installer as a GitHub Release (notes in `desktop/release/RELEASE_NOTES_v0.1.0.md`, not tracked); if LICENSE changes, regenerate `desktop/build/license.txt` to match.

## 2026-12-12 (later)
- **Done:** UI polish from a design critique (26/40): result-first layout with the full request, citation chips in every model-written string, stack-trace lines highlighted in evidence, repo-grounded Ask examples, collapsible claims, Copy patch, Ctrl+Enter; heat line cools only on live runs. App icon (`desktop/build/make_icon.py`). Installer rebuilt (189 MB, icon verified), 11/11 desktop checks pass.
- **Also done:** 8-page user guide `docs/FORGE_User_Guide.pdf` (linked from the README), built by `scripts/generate_user_guide.py` (reportlab 5.1.3, not in requirements-dev) from `docs/user-guide/images/`.
- **Still open from the critique:** URL routes (reload/back), a Stop button for running investigations, arrow-key tab navigation.
- **Next:** publish the installer as a GitHub Release (ask first); desktop users must build the sandbox image from a clone (the Dockerfile is not bundled).
- **Do not touch:** dataset labels and `debug_requests_v2_32_3/{cases,built}.json`; `.env`; saved results in `docs/eval/`.

## 2026-12-12
- **Done:** request guard (ADR-027): the API answers only localhost Host names (stops DNS rebinding) and refuses state-changing requests from other websites (stops cross-site form posts). Verified live: 400 / 403 for the attacks, UI search still 200. 140 tests pass.
- **Also done:** README "What it looks like" section with three screenshots of real runs (Ask, Debug, Search), captured at 2x with headless Edge.
- **Also done:** models run on ONNX Runtime by default (ADR-028), with PyTorch optional. Parity: cosine 1.000000 and reranker scores within 3.4e-6. Both retrieval evals re-run with identical results (EVALUATION §3c). Image 2.51 GB → 880 MB; indexing about 15% faster. CI no longer installs PyTorch.
- **Also done:** Windows desktop app (ADR-029): Electron shell + PyInstaller-frozen backend (228 MB, no PyTorch), key in Settings (safeStorage), per-launch port + token cookie. Installer 180 MB (`desktop/release/`, not committed, not published). 11/11 end-to-end checks on the packaged app.
- **Next:** decide whether to publish the installer as a GitHub Release; code signing if it ever gets real users; app icon.
- **Do not touch:** dataset labels and `debug_requests_v2_32_3/{cases,built}.json`; `.env`; saved results in `docs/eval/`.

## 2026-12-11 (later)
- **Done:** `docker compose up --build` launches FORGE at 127.0.0.1:8000 (one image, UI served by FastAPI, volumes for data and models). The sandbox is opt-in via `compose.sandbox.yaml` (Docker socket + volume-subpath mounts, ADR-026). All verified live: indexing, three search modes and a live investigation in the container, plus a sandbox test run with the override. CI workflow added (backend tests + frontend build). 136 tests pass.
- **Broken / risky:** the image is 2.51 GB (CPU PyTorch). CI has not run on GitHub yet (first push). The opt-in mode gives the container the host's Docker socket.
- **Next:** push and check CI; README screenshots / demo; desktop installer like DocLAMAR (Electron + PyInstaller, ONNX models, re-run the retrieval eval); Host-header check and per-launch token (DNS rebinding).
- **Do not touch:** dataset labels and `debug_requests_v2_32_3/{cases,built}.json`; `.env`; saved results in `docs/eval/`.

## 2026-12-11
- **Done:** answer-eval fixes: an `absence` claim kind and a fast path for questions (ADR-025). v2 re-run: the workflow is now at the baseline's cost (2 calls, 1.04× tokens), quality unchanged. Injected-bug debugging benchmark (10 cases, cases committed before any model run): the workflow's fix works in the sandbox for 9/10 vs 4/10 for direct RAG, with no wrong fixes (EVALUATION §7b).
- **Broken / risky:** 10 cases only (sign test p = 0.06). One model, one run. Review and test generation are not evaluated. The fast path's effect on multi-step questions is unmeasured.
- **Next:** Docker Compose launch; README screenshots and demo; more debug cases or a second library; a review / test-generation evaluation.
- **Do not touch:** dataset labels and `debug_requests_v2_32_3/{cases,built}.json`; `.env`; saved results in `docs/eval/`.

## 2026-12-10
- **Done:** answer evaluation completed on `gemini-3.7-flash` after billing was enabled (13 questions, 67 calls, 412k tokens, no API failures). Baseline and workflow tie on quality (both 10/10 grounded, ~95% supported, 3/3 unanswerable declined); the workflow costs 1.4× the tokens. Written up in EVALUATION §7.
- **Broken / risky:** the claim schema has no "not found" kind, so correct absence answers count as uncited facts.
- **Next:** a "not found" claim kind; harder multi-hop or debug questions for a second answer run; Docker Compose launch; README screenshots; TypeScript held-out set.
- **Do not touch:** both datasets' labels; `.env`; the saved answer results (`docs/eval/answer_*`).

## 2026-12-09
- **Done:** removed the engineering handbook (Markdown chapters, PDF, generator script and its two dev dependencies) from the repository. ADR-017 is marked withdrawn; the README links ARCHITECTURE, DECISIONS and EVALUATION instead.
- **In progress:** answer eval still paused, with no units scored (model/billing choice pending).
- **Next:** answer eval → EVALUATION §7; Docker Compose launch; README screenshots; TypeScript held-out set.
- **Do not touch:** both datasets' labels (`requests_v2_32_3.json`, `httpx_0_29_0.json`); `.env`.

## 2026-12-08 (later)
- **Done:** answer eval made resumable, with API failures (quota, 503/504) discarded instead of scored. Held-out retrieval set on httpx 0.29.0 (34 questions, committed before indexing). Code-first ranking (ADR-024) is now the default: auto MRR@10 0.755 → 0.883 on requests, 0.721 → 0.865 held-out. The router's overall edge did not hold on held-out (ADR-019 update). Fixed an API test that launched real containers. 122 tests pass.
- **In progress:** answer eval paused, with no units scored. `gemini-3.7-flash` returned 503/504 on 13 of 16 calls. Waiting on the owner's choice: billing, flash-lite, or another provider.
- **Broken / risky:** code-first cannot lose on code-only labels, so its cost (fewer tests in evidence) is unmeasured until the answer eval runs.
- **Next:** answer eval → EVALUATION §7; Docker Compose launch; README screenshots; TypeScript held-out set.
- **Do not touch:** both datasets' labels (`requests_v2_32_3.json`, `httpx_0_29_0.json`); `.env`.

## 2026-12-08
- **Done:** Docker sandbox verified live (Docker Desktop 29.10.1). `scripts/verify_sandbox.py`: 10/10 escape attempts blocked, timeout kill, negative control fails as expected. Generated and existing tests ran end to end. Fixed: all-passed runs labelled "unexpected exit code"; generated tests copying the implementation (contract-based oracle, ADR-023); the Tests view losing its run after reload. 113 tests pass.
- **In progress:** nothing running. Commits since the first push are local only (not pushed).
- **Broken / risky:** the oracle is the model's reading of the docstring (its bug explanation was wrong once); memory/fork-bomb limits and the dependency-install step were not exercised live.
- **Next:** answer eval (needs billing or a multi-day run); Docker Compose one-command launch; README screenshots from live runs; held-out retrieval set.
- **Do not touch:** evaluation labels; `.env` (local secrets, git-ignored).

## 2026-12-07
- **Done:** Gemini key verified; first live investigation (gemini-3.7-flash) passed with high confidence; fixed the blank-`.env` startup crash, tests reading a real `.env`, combined `[E1, E5]` citations, and fail-fast on daily-quota 429s (108 tests pass). Project published to GitHub.
- **In progress:** nothing running. The answer evaluation was started and deliberately stopped (no partial numbers written).
- **Broken / risky:** the API key is on the free tier (20 requests/day per model), so the full answer eval (~100 calls) cannot run on it; `gemini-3.5-flash` showed sustained 503s.
- **Next:** billing, or a multi-day run → `scripts/evaluate_answers.py --limit 10 --workers 3` → EVALUATION §7 → regenerate the PDF. Docker is still needed for live sandbox runs.
- **Do not touch:** evaluation labels; `.env` (local secrets, git-ignored).

## 2026-12-06
- **Done:** full FORGE build (backend, LangGraph agent, React UI, Docker runner, retrieval eval on psf/requests, handbook PDF from `scripts/generate_handbook.py`).
- **Broken / risky:** `auto` retrieval router was tuned on its own eval set (optimistic); Docker execution not yet run live.
- **Next:** add `GEMINI_API_KEY` → `scripts/check_gemini.py` → `scripts/evaluate_answers.py`; install Docker → build `forge-runner:py312` → run a generated test.
- **Do not touch:** `backend/app/evaluation/datasets/*.json` labels (changing them after seeing results invalidates the evaluation).
