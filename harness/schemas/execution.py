"""Контракт эксплуатационных лимитов."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Limit = Annotated[int, Field(strict=True, gt=0)]


class Concurrency(BaseModel, extra="forbid"):
    generation: Limit
    scoring: Limit
    validation: Limit


class Provider(BaseModel, extra="forbid"):
    concurrency: Limit


class Execution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concurrency: Concurrency
    providers: dict[str, Provider]
