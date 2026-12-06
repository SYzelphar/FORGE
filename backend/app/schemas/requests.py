"""Validated request bodies for the HTTP API.

Every user input is length-limited and shape-checked here before any service code sees it.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app.retrieval.hybrid import RetrievalMode


class GitRepositoryRequest(BaseModel):
    url: str = Field(min_length=10, max_length=500, examples=["https://github.com/psf/requests"])
    branch: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=80)


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    mode: RetrievalMode | None = Field(default=None, description="Defaults to the agent's configured mode")
    top_k: int = Field(default=8, ge=1, le=30)


class AskRequest(BaseModel):
    task_type: Literal["ask"]
    question: str = Field(min_length=3, max_length=4000)


class DebugRequest(BaseModel):
    task_type: Literal["debug"]
    description: str = Field(min_length=3, max_length=8000, description="What is going wrong")
    error_text: str | None = Field(default=None, max_length=30_000, description="Error message or stack trace")


class ReviewRequest(BaseModel):
    task_type: Literal["review"]
    code: str | None = Field(default=None, max_length=40_000, description="Pasted snippet to review")
    language: str | None = Field(default=None, max_length=30)
    path: str | None = Field(default=None, max_length=500, description="Or: an indexed file to review")
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    focus: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _one_target(self) -> ReviewRequest:
        if bool(self.code and self.code.strip()) == bool(self.path):
            raise ValueError("Provide exactly one of `code` (a snippet) or `path` (an indexed file).")
        return self


class TestGenRequest(BaseModel):
    task_type: Literal["testgen"]
    symbol_id: int = Field(ge=1)
    instructions: str | None = Field(default=None, max_length=1000)


InvestigationRequest = Annotated[
    AskRequest | DebugRequest | ReviewRequest | TestGenRequest, Field(discriminator="task_type")
]


class UpdateGeneratedTestRequest(BaseModel):
    code: str = Field(min_length=1, max_length=100_000)


class RunExistingTestsRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500, examples=["tests/test_utils.py", "tests"])
