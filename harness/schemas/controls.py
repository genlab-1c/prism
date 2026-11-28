"""Ожидаемые результаты контрольных решений одной задачи."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ControlManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    total: int = Field(gt=0)
    passed: dict[str, int] = Field(min_length=1)
    platform_error_tests: dict[str, int] = Field(default_factory=dict)
    lock_before_read: dict[str, bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_counts(self):
        for name, count in self.passed.items():
            if not 0 <= count <= self.total:
                raise ValueError(f"{name}: ожидается от 0 до {self.total} проверок")
        for name, count in self.platform_error_tests.items():
            if name not in self.passed or not 1 <= count <= self.total - self.passed[name]:
                raise ValueError(f"{name}: неверное число проверок с ошибкой платформы")
        for name in self.lock_before_read:
            if name not in self.passed:
                raise ValueError(f"{name}: нет контрольного решения для проверки блокировки")
        return self
