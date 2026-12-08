# 1. Project Overview

## What FORGE is

FORGE is an agentic software-engineering assistant for **unfamiliar repositories**. You give it a ZIP or a
Git URL. It parses the code with Tree-sitter, builds a semantic index (FAISS over bge-small embeddings)
and a keyword index (BM25), and stores every symbol, import and call site in SQLite. On top of that index,
a LangGraph workflow plans an investigation, gathers evidence with read-only tools, drafts findings, and
**verifies them against the repository** before anything reaches the user. It can answer questions,
diagnose bugs from stack traces, review code, and generate unit tests that run only inside a Docker
sandbox, and only when the user approves.

## The problem it solves

A developer new to a codebase spends most of their time *locating*: where is the behaviour implemented,
what calls it, what breaks if it changes, which line actually raised this error. Two tools are usually
reached for, and both fall short:

* **Text and code search** (grep, IDE search) finds strings, not meaning. "How are redirects handled?"
  has no single string to search for, and grep has no idea that `resolve_redirects` is the answer.
* **Generic LLM chat** reads meaning well but answers from general knowledge of similar projects. It
  invents file names, line numbers and helper functions that sound right, and it cannot tell you which
  parts of its answer it actually saw in *this* repository.

FORGE combines retrieval that understands code structure with an LLM that is only allowed to cite what
was retrieved, and then checks the citations mechanically.

## Core features (all implemented)

| Feature | What it does | Where |
|---|---|---|
| Ingestion | ZIP upload or hardened Git clone; `.gitignore` and exclusions; progress; statistics | `backend/app/ingestion` |
| Code intelligence | Tree-sitter symbols, imports and calls (Python, JS, TS/TSX); syntax-aware chunks | `backend/app/parsing` |
| Retrieval | semantic, keyword, hybrid (RRF), hybrid + rerank, and a measured `auto` router | `backend/app/retrieval` |
| Investigations | LangGraph planner → researcher → drafter → verifier → finalizer, bounded loop | `backend/app/agents` |
| Debugging | stack-trace mapping, root causes, fixes as **verified diffs**, impact analysis | `agents/tasks/debug.py` |
| Code review | AST rules plus LLM findings; confirmed vs potential decided by evidence | `agents/tasks/review.py` |
| Test generation | pytest files validated against real symbols; Docker execution on approval | `agents/tasks/testgen.py`, `execution/` |
| Workspace UI | React: repositories, tabs, live agent activity (heat line), evidence panel | `frontend/src` |
| Evaluation | 40 labelled retrieval questions plus 34 held-out ones on a second repository, 5 configurations, reproducible scripts | `scripts/`, `docs/EVALUATION.md` |

## Evidence, inference, hypothesis

Every substantive statement FORGE returns is a **claim** with a kind and its evidence ids:

* **fact**: directly visible in a cited evidence item (`E3`, which is `src/requests/auth.py:25-66`);
* **inference**: reasoned from cited evidence;
* **hypothesis**: plausible but needing verification, such as a root-cause candidate.

The verifier marks each claim *supported*, *partially supported* or *unsupported*. A claim that is still
unsupported after the last research round is listed under "Statements FORGE could not verify", and it
lowers the confidence, which is computed by rules, not self-reported by the model.

## Capabilities and limitations at a glance

* **Works today, verified:** ingestion and indexing (measured on psf/requests: 88 files in 37.5 s on
  CPU), all retrieval modes (measured), the complete agent workflow, debugging, review, test-generation
  logic, the API, the UI (checked in a browser), 113 automated backend tests, one live Gemini
  investigation end to end (high confidence, 6/6 claims supported; EVALUATION §7), and Docker execution
  (isolation probe 10/10 blocked, timeout kill, generated tests run end to end; EVALUATION §8).
* **Built but not verified on the build machine:** the answer-quality evaluation (blocked by the API key's
  free-tier quota of 20 requests/day per model). It fails closed with a clear message rather than
  pretending.
* **Out of scope for this version:** languages beyond Python and JS/TS for parsing (others are indexed as
  text), incremental indexing, multi-user deployment, automatic code modification.
