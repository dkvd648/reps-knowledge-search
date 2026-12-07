"""API bodies. Extra fields are ignored so a client cannot send a scope."""

from pydantic import BaseModel, ConfigDict, Field


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=80)
    rerank: bool = True


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str
    trace_id: str
    vote: str
    correction: str | None = None
