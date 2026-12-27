# Product

<!-- impeccable:product-schema 1 -->

> Product brief for FORGE (2026-12-06). Facts marked *(inferred)* are reasonable readings of the project
> brief rather than confirmed requirements.

## Platform

web

## Stack

React + TypeScript + Tailwind CSS (Vite), FastAPI backend — pinned by the project brief.

## Users

- **Primary:** a software developer dropped into an unfamiliar Git repository who needs to understand it,
  find where behaviour lives, investigate a bug, review code or get tests written — at a desk, in a long
  working session, next to their editor and terminal *(inferred)*.
- **Secondary:** technical interviewers and reviewers evaluating FORGE as a portfolio project; they
  open it to see how the system reasons, not just what it answers.

## Product Purpose

FORGE is an agentic software-engineering assistant. It indexes a repository (ZIP or Git URL), retrieves
code with hybrid semantic + keyword search, and runs a bounded LangGraph investigation
(planner → researcher → verifier) to answer questions, diagnose bugs, review code and generate tests — always
with file paths and line numbers as evidence. Success: every answer can be traced to real source lines, and
the user can see when FORGE is unsure.

## Positioning

Not a chatbot over code: FORGE separates *facts found in the repository*, *inferences* and *hypotheses*,
verifies citations deterministically (paths exist, quoted code is at the cited lines, proposed edits apply)
before showing them, and executes generated tests only in a Docker sandbox and only when the user approves.

## Operating Context

- Runs locally on the developer's machine: FastAPI on :8000, the web UI on :5173.
- Repositories are untrusted input (prompt-injection, unsafe archives); nothing runs outside Docker.
- Investigations take seconds to minutes; progress must be visible step by step from real backend events.
- An LLM API key (Gemini, OpenAI or Anthropic) and Docker are optional at startup; features that need them must say so plainly.

## Capabilities and Constraints

- Repository ingestion (ZIP upload, allowlisted Git hosts), structure + indexing stats.
- Search playground over five retrieval modes (semantic, keyword, hybrid, hybrid_rerank, auto).
- Investigations: Ask, Debug (stack traces → root causes → verified diffs, never auto-applied), Review
  (confirmed vs potential findings), Test generation (pytest; Python targets only) + sandboxed execution.
- Investigation history with the full event trace, evidence, verification issues and token metrics.
- Terminology: *evidence* (E1…En), *claim*, *verdict*, *confidence*, *round*, *sandbox*.
- No fake functionality: every control maps to a real endpoint; unavailable capabilities are explained.

## Brand Commitments

- Name: **FORGE**. Brief asks for a dark, sophisticated, developer-focused workspace that looks like a modern
  developer tool rather than a generic chatbot.

## Evidence on Hand

- Real evaluation results in `docs/eval/` (retrieval metrics on psf/requests v2.32.3).
- Sample repository fixture: `backend/tests/fixtures/sample_repo` (ShopApp, synthetic, made for tests/demos).
- No users, customers, testimonials or benchmarks beyond `docs/eval/` exist; none may be invented.

## Product Principles

1. Evidence before prose: a statement without a source location is a hypothesis, and looks like one.
2. Show the work: the agent's real steps, tool calls and verification are first-class content.
3. Honest uncertainty beats confident fiction; "not found" is a valid answer.
4. Nothing irreversible happens without the user: diffs are proposals, tests run only on approval.

## Accessibility & Inclusion

No product-specific requirement established *(inferred: WCAG 2.2 AA contrast and full keyboard operation as the floor)*.
