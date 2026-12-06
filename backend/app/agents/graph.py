"""Builds the LangGraph StateGraph for investigations (ADR-010).

Edges:
    START ─▶ intake ─▶ planner ─▶ researcher ─▶ drafter ─▶ verifier
    verifier ─▶ researcher   if the verifier requested follow-up research and rounds remain
    verifier ─▶ finalizer    otherwise
    any node ─▶ finalizer    if it set state["error"]
    finalizer ─▶ END
Termination is guaranteed twice over: the verifier stops requesting research once
`research_round >= FORGE_MAX_RESEARCH_ROUNDS`, and LangGraph's `recursion_limit` caps total steps.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents import nodes
from app.agents.state import AgentContext, InvestigationState

RECURSION_LIMIT = 30


def _next_unless_error(next_node: str) -> Callable[[InvestigationState], str]:
    def route(state: InvestigationState) -> str:
        return "finalizer" if state.get("error") else next_node

    route.__name__ = f"to_{next_node}_unless_error"
    return route


def route_after_verifier(state: InvestigationState) -> str:
    if state.get("error"):
        return "finalizer"
    verification = state.get("verification") or {}
    return "researcher" if verification.get("needs_more_research") else "finalizer"


@lru_cache(maxsize=1)
def build_graph() -> Any:
    graph = StateGraph(InvestigationState, context_schema=AgentContext)
    graph.add_node("intake", nodes.intake)
    graph.add_node("planner", nodes.planner)
    graph.add_node("researcher", nodes.researcher)
    graph.add_node("drafter", nodes.drafter)
    graph.add_node("verifier", nodes.verifier)
    graph.add_node("finalizer", nodes.finalizer)

    graph.add_edge(START, "intake")
    graph.add_conditional_edges("intake", _next_unless_error("planner"), ["planner", "finalizer"])
    graph.add_conditional_edges("planner", _next_unless_error("researcher"), ["researcher", "finalizer"])
    graph.add_conditional_edges("researcher", _next_unless_error("drafter"), ["drafter", "finalizer"])
    graph.add_conditional_edges("drafter", _next_unless_error("verifier"), ["verifier", "finalizer"])
    graph.add_conditional_edges("verifier", route_after_verifier, ["researcher", "finalizer"])
    graph.add_edge("finalizer", END)
    return graph.compile()


def run_graph(initial_state: InvestigationState, context: AgentContext) -> InvestigationState:
    graph = build_graph()
    return graph.invoke(initial_state, context=context, config={"recursion_limit": RECURSION_LIMIT})
