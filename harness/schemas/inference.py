"""Условия маршрута агрегатора и проверка свидетельств по запросам."""

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

Quantization = Literal["int4", "int8", "fp4", "fp6", "fp8", "fp16", "bf16", "fp32"]
QUANTIZATIONS = get_args(Quantization)


def reported_quantization(value):
    """Только явный ответ шлюза. Суффикс запрошенного slug доказательством не служит."""
    if isinstance(value, str) and value.strip().casefold() in QUANTIZATIONS:
        return value.strip().casefold()
    return None


class InferenceProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    gateway: Literal["openrouter", "aitunnel"]
    endpoint: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*(/[a-zA-Z0-9][a-zA-Z0-9_.-]*)*$")
    allow_fallbacks: Literal[False] = False
    metadata_max_tokens: int = Field(default=4096, gt=0)
    reasoning_effort: str | None = None

    quantization: Quantization | None = None

    @model_validator(mode="after")
    def consistent_variant(self):
        parts = self.endpoint.casefold().split("/")[1:]
        if self.quantization and any(q in QUANTIZATIONS and q != self.quantization for q in parts):
            raise ValueError("Квантизация противоречит выбранному endpoint")
        return self

    def status(self, actual: str | None, quantization=None) -> str:
        route = self._endpoint_status(actual)
        observed = reported_quantization(quantization)
        if isinstance(actual, str):
            variants = set(actual.strip().casefold().split("/")[1:]).intersection(QUANTIZATIONS)
            if variants and any(q and variants != {q} for q in (observed, self.quantization)):
                return "mismatch"
        if self.quantization:
            if observed and self.quantization != observed:
                return "mismatch"
            if route == "verified" and not observed:
                return "unverified"
        return route

    def _endpoint_status(self, actual: str | None) -> str:
        if not isinstance(actual, str) or not actual.strip():
            return "unverified"
        expected = self.endpoint.casefold()
        actual = actual.strip().casefold()
        if actual == expected or actual.startswith(expected + "/"):
            return "verified"
        if expected.startswith(actual + "/"):
            return "unverified"
        return "mismatch"

    def check_run(self, calls: list[dict], *, metadata: bool, search_refusal: bool = False) -> str:
        stages = set()
        incomplete = False
        for row in calls:
            if row.get("channel") != self.gateway or row.get("requested_endpoint") != self.endpoint:
                if row.get("requested_endpoint"):
                    return "mismatch"
                incomplete = True
            if row.get("requested_quantization") != self.quantization:
                if row.get("requested_quantization") is not None:
                    return "mismatch"
                incomplete = True
            if row.get("stage") not in {"metadata", "code"}:
                incomplete = True
            if row.get("status") != 200:
                continue
            status = self.status(row.get("provider"), row.get("quantization"))
            if status == "mismatch" or row.get("reasoning_effort") != self.reasoning_effort:
                return "mismatch"
            if row.get("stage") == "metadata" and (
                row.get("max_tokens") != self.metadata_max_tokens or row.get("temperature") != 0
            ):
                return "mismatch"
            incomplete |= status != "verified"
            stages.add(row.get("stage"))
        if search_refusal:
            return "verified" if not incomplete and stages == {"metadata"} else "unverified"
        if incomplete or "code" not in stages or (metadata and "metadata" not in stages):
            return "unverified"
        return "verified"
