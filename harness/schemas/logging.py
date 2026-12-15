"""Контракт настроек технического журнала."""

from typing import Literal, get_args

from pydantic import BaseModel, Field, StrictBool

Level = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
Component = Literal[
    "runtime",
    "bank",
    "generation",
    "context",
    "inference",
    "execution",
    "scoring",
    "cache",
    "audit",
]
LEVELS = get_args(Level)
COMPONENTS = get_args(Component)


class FilePolicy(BaseModel, extra="forbid"):
    rotation_mb: int = Field(default=50, strict=True, ge=1)
    retention_days: int = Field(default=30, strict=True, ge=1)


class LoggingSettings(BaseModel, extra="forbid"):
    enabled: StrictBool
    level: Level
    file: FilePolicy = Field(default_factory=FilePolicy)
    components: dict[Component, Level] = Field(default_factory=dict)


EVENTS = {
    "runtime": "command_started command_finished interrupted command_failed session_closed run_ready run_summary",
    "bank": "bank_loaded check_finished check_controls check_packages validation_failed",
    "generation": "transport_failed api_response request_retry request_failed request_succeeded generation_pair_incomplete generation_exception budget_reached attempt_finished",
    "context": "metadata_round metadata_limit metadata_failed metadata_finished",
    "inference": "route_mismatch route_unverified",
    "execution": "container_start container_finish container_timeout container_failed onec_started",
    "scoring": "score_started score_saved score_batch_started score_batch_saved scoring_infrastructure_failure missing_axis",
    "cache": "cache_hit cache_miss cache_invalid cache_write_failed",
    "audit": "audit_completed audit_failed",
}
EVENT_COMPONENT = {name: group for group, names in EVENTS.items() for name in names.split()}
