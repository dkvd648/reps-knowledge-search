"""API bodies. Extra fields are ignored so a client cannot send a scope."""

from pydantic import BaseModel, ConfigDict, Field


class SearchIn(BaseModel):
    """Scope fields other than company_id are ignored. company_id is checked, not trusted as a filter."""

    model_config = ConfigDict(extra="ignore")
    user_id: str = Field(min_length=1, max_length=64)
    company_id: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=80)
    rerank: bool = True


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str = Field(min_length=1, max_length=64)
    company_id: str = Field(min_length=1, max_length=64)
    trace_id: str = Field(min_length=1, max_length=64)
    vote: str = Field(min_length=2, max_length=8)
    correction: str | None = Field(default=None, max_length=2000)
