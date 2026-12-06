# 6. LangGraph and the Agentic Workflow

## 6.1 Why LangGraph

An investigation is a process with a known shape (plan, gather, write, check, maybe gather again) and
it must be **bounded, observable and testable**. LangGraph models it as an explicit state machine: nodes are
plain Python functions, edges are declared, and conditional edges are ordinary functions of the state. The
alternatives were a single prompt (no verification, no loop), a free-form ReAct agent (unbounded, harder to
test, the LLM chooses tools in an open loop), or many specialised agents (more prompts, more cost, more
failure points). ADR-010 records the choice.

## 6.2 StateGraph and shared state

`StateGraph(InvestigationState, context_schema=AgentContext)` (`agents/graph.py`):

* **State**: a `TypedDict` that every node reads. Each node returns only the keys it changes, and LangGraph
  merges them in. FORGE's state is JSON-serialisable (request, signals, plan, pending and executed tool
  calls, evidence, draft, verification, round counter, final result), so a run can be logged and inspected.
* **Runtime context**: live objects that must not live in state (the LLM client, the tool context with the
  repository path, the event sink, the token tracker), passed as `invoke(..., context=AgentContext(...))`
  and received by nodes as `runtime.context`. This is also how tests inject a scripted LLM.

## 6.3 Nodes

| Node | Role | LLM? | Output |
|---|---|---|---|
| intake | understand the request deterministically | no | stack frames, AST findings, test target; seed evidence and seed tool calls |
| planner | **Planner** | yes, `PlanOutput` | understanding, steps, up to 8 allowlisted tool calls (merged with seed calls) |
| researcher | **Repository Researcher** | no | executes validated tool calls, traces callers (debug), merges evidence, round + 1 |
| drafter | response generation | yes, task schema | draft with claims citing evidence ids |
| verifier | **Verifier** | judge call | deterministic issues, per-claim verdicts, follow-up calls, `needs_more_research` |
| finalizer | assemble the result | no | sections, claims with verdicts, unverified list, computed confidence |

Every node is wrapped by `nodes.node(...)`, which emits `node_start` / `node_end` events with timing and
turns any exception into `state["error"]`. A failure therefore routes to the finalizer and the run never
hangs.

## 6.4 Conditional routing and the bounded loop

```python
graph.add_conditional_edges("drafter", _next_unless_error("verifier"), ["verifier", "finalizer"])
graph.add_conditional_edges("verifier", route_after_verifier, ["researcher", "finalizer"])

def route_after_verifier(state):
    if state.get("error"):
        return "finalizer"
    return "researcher" if state["verification"]["needs_more_research"] else "finalizer"
```

`needs_more_research` is true only when **all** of these hold: something is wrong (an unsupported claim, a
failed deterministic check, or the draft admits insufficient evidence); rounds remain
(`research_round < FORGE_MAX_RESEARCH_ROUNDS`, default 3); and at least one follow-up call is **new**.
There is a second, independent bound: `recursion_limit=30` on the graph.

## 6.5 An actual state trace (re-investigation)

The trace below was recorded from a real run on the ShopApp fixture. The LLM steps were played by the test
suite's scripted model, which planted the false claim "users are stored in PostgreSQL" and a judge that
rejects it. Every tool call, evidence item, routing decision and event was produced by FORGE's real code.

| Step | State change (real) |
|---|---|
| intake | `signals = {}`; `research_round = 0` |
| planner | `pending_calls = [search_code "password hashing and login", find_symbol login, find_callers verify_password]` |
| researcher (round 1) | 3 calls ok; evidence E1–E6 (`shopapp/auth.py:1-7`, `:14-15`, `:10-11`, `:18-25`, `shopapp/api.py:10-12`, `:1-7`); `research_round = 1` |
| drafter | draft: "Users are stored in PostgreSQL [E1]" |
| verifier | 0/1 supported, 1 unsupported → follow-ups `find_symbol Database`, `search_code "users dict storage insert_user"` → **researcher** |
| researcher (round 2) | 2 calls ok; E7 `shopapp/db.py:4-17` (class Database), E8 `shopapp/db.py:1-1`; `research_round = 2` |
| drafter → verifier | still unsupported; the judge asked for the same two calls again |
| researcher (round 3) | both calls **skipped as repeats**; 0 new evidence |
| verifier → finalizer | round limit reached → confidence **low**; the claim is listed as unverified |

Metrics recorded: 7 LLM calls, 5 tool calls, 0 rejected, 3 rounds. **Round 3 was wasted**: it could not
add evidence but still cost a draft and a judge call. That observation led to the "at least one follow-up
must be new" condition in §6.4, which is now covered by `test_repeated_follow_ups_stop_the_loop_early`.

## 6.6 How verification reduces unsupported responses

1. **Constrained input.** The drafter sees only evidence it can cite by id.
2. **Constrained output.** Structured JSON per schema: claims must carry `kind` and `evidence_ids`.
3. **Deterministic checks** (`agents/verification.py`): unknown ids; facts and inferences with no
   citation; file paths that do not exist; line numbers past the end of the file; identifiers in backticks
   that appear nowhere in the evidence (a warning); and per task, edits that do not apply, quotes not at
   the cited lines, or tests importing invented names.
4. **LLM judge.** Per claim: supported, partially supported or unsupported, plus missing information and
   follow-up tool calls.
5. **Re-research, then honesty.** Problems trigger bounded re-research. Whatever survives is labelled
   unverified, and confidence drops: high only when every claim is supported and every check passes.

## 6.7 Why three roles, not many agents

Each extra agent adds prompts, tokens and another way to fail, but no new capability: a "security
agent" or "test agent" would be the same planner–research–verify loop with different instructions. FORGE
puts the per-task differences into **task profiles** (`agents/tasks/*`: an intake, an output schema,
instructions, checks, and a result builder) and keeps one graph. The Researcher is deliberately not an
LLM: tool execution is deterministic, repeatable and free.
