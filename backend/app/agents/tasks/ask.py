"""Evidence-grounded repository Q&A."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.agents.tasks.base import Claim, TaskProfile


class AnswerDraft(BaseModel):
    answer_markdown: str = Field(
        description="Markdown answer. Lead with a direct answer, then details. Cite evidence inline as [E1]."
    )
    claims: list[Claim] = Field(description="Every substantive statement in the answer, with supporting evidence ids")
    insufficient_evidence: bool = Field(description="True if the evidence does not answer the question")
    missing_information: list[str] = Field(description="What would be needed to answer fully (empty if nothing)")


class AskTask(TaskProfile):
    name = "ask"
    draft_schema = AnswerDraft
    planner_guidance = (
        "Goal: answer a question about this repository. Find where the relevant behaviour is implemented, "
        "and when the question is about flow or impact, also trace callers and file dependencies."
    )

    def request_text(self, request: dict[str, Any]) -> str:
        return request["question"]

    def draft_instructions(self, state: Any) -> str:
        return (
            "Answer the user's question using only the evidence below.\n"
            "- Start with a direct answer in 1-3 sentences, then explain with file paths and line ranges.\n"
            "- Cite evidence inline as [E#] right after the statement it supports.\n"
            "- Put every substantive statement in `claims` with its kind and evidence ids.\n"
            "- If the evidence does not contain the answer, say so, set insufficient_evidence=true and list what is "
            "missing. Do not fill gaps with general knowledge about similar projects."
        )

    def response_text(self, draft: AnswerDraft) -> str:
        return draft.answer_markdown + "\n" + "\n".join(c.statement for c in draft.claims)

    def build_result(self, draft: AnswerDraft, state: Any, ctx: Any) -> dict[str, Any]:
        return {"answer_markdown": draft.answer_markdown, "missing_information": draft.missing_information}
