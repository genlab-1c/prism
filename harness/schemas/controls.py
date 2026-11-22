"""Ожидаемые результаты контрольных решений одной задачи."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ControlManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    total: int = Field(gt=0)
    passed: dict[str, int] = Field(min_length=1)

    @model_validator(mode="after")
    def check_counts(self):
        for name, count in self.passed.items():
            if not 0 <= count <= self.total:
                raise ValueError(f"{name}: ожидается от 0 до {self.total} проверок")
        return self
