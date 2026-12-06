# 2. System Architecture

FORGE is a **modular monolith**: one React app and one FastAPI process, with clear internal packages.
Figure 2.1 shows the components and Figure 2.2 the agent workflow. The reference tables below come
straight from `docs/ARCHITECTURE.md`, so the handbook and the repository documentation cannot drift apart.

<!-- diagram:system -->

## How a request travels (one example, entry to output)

1. The user types *"Which functions handle database connections?"* on the Ask tab. React calls
   `POST /api/repositories/{id}/investigations` with `{"task_type": "ask", "question": …}`.
2. `api/routes.py` validates the body with the `AskRequest` Pydantic model and calls
   `investigation_service.start_investigation`. That service checks the repository is indexed and an LLM
   is configured, inserts an `investigations` row, and submits `run_investigation` to the agent thread
   pool. The HTTP call returns **202** with the investigation id.
3. The browser opens `GET /api/investigations/{id}/events` (Server-Sent Events) and renders each event as
   it is written.
4. In the background thread, `agents/graph.run_graph` executes the StateGraph. Each node writes events
   to `investigation_events` through a `DatabaseEventSink`; that is what the stream tails.
5. The finalizer produces the result dict. The service stores it with metrics (tokens, LLM calls, rounds,
   tool calls) and emits a `done` event. The stream sends `event: end`, and the UI fetches the full result.

<!-- diagram:workflow -->

<!-- include:../ARCHITECTURE.md -->
