"""Схемы версионируемых условий генерации и исполнения."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.schemas.releases import Category, Identifier, Version, Versioned


class Platform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image: str = Field(pattern=r"^[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9_.-]+$")
    version: str = Field(pattern=r"^8\.\d+(?:\.\d+)?$")
    build: str | None = Field(default=None, pattern=r"^8\.\d+\.\d+\.\d+$")

    @model_validator(mode="after")
    def consistent(self):
        if self.build and not self.build.startswith(self.version + "."):
            raise ValueError("Сборка 1С не соответствует целевой версии")
        return self


class Tool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Version


class Analyzer(Tool):
    categories: frozenset[Category] = Field(min_length=1)


class Tools(BaseModel):
    model_config = ConfigDict(extra="forbid")
    onescript: Tool | None = None
    bsl_ls: Analyzer | None = None
    onec: Platform | None = None


class EnvironmentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    tools: Tools

    def validate_categories(self, categories: set[str]):
        if bool(self.tools.onescript) != ("A" in categories) or bool(self.tools.onec) != (
            "B" in categories
        ):
            raise ValueError(f"{self.id}: исполнители не соответствуют категориям выпуска")
        supported = self.diagnostics
        if not supported <= categories or ("A" in categories and "A" not in supported):
            raise ValueError(f"{self.id}: неверные категории BSL LS")

    @property
    def diagnostics(self):
        return self.tools.bsl_ls.categories if self.tools.bsl_ls else frozenset()

    @property
    def platform(self) -> Platform:
        if self.tools.onec is None:
            raise ValueError(f"{self.id}: нет платформы 1С")
        return self.tools.onec


class PromptProfile(BaseModel):
    # Пробелы и завершающие переводы строк являются частью исторического промпта.
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    version: Version
    system: dict[Category, str]


class DiscoveryPrompt(BaseModel):
    # Не обрезаем завершающие переводы строк при загрузке шаблонов.
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    version: Version
    interface: Versioned
    metadata_search: str
    metadata_user: str
