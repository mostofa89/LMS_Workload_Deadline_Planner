"""What the bodies of the web pages' addresses share: camelCase names, and dates that carry a time zone."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.views.milestone_schemas import AwareModel


class UIModel(BaseModel):
    """Screen-route body: camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class UIAwareModel(UIModel, AwareModel):
    pass


class LongReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)
