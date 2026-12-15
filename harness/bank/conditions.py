"""Манифест выпуска выбирает профиль промптов и требования к платформе."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from string import Formatter

from harness import PRISM
from harness.bank import releases
from harness.schemas.environment import EnvironmentProfile, PromptProfile


def _template(text, field):
    names = [
        (name, spec, conversion)
        for _, name, spec, conversion in Formatter().parse(text)
        if name is not None
    ]
    if not text.strip() or any(item != (field, "", None) for item in names):
        raise ValueError(f"Недопустимый шаблон, разрешено только {{{field}}}")
    return len(names)


def _digest(text):
    return sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Conditions:
    prompts: PromptProfile
    environment: EnvironmentProfile
    system: dict[str, str]
    search: str
    metadata_max_tokens: int = 4096
    independent_trials: bool = False

    def snapshot(self, category):
        prompt = self.system[category]
        data = dict(
            id=self.prompts.id,
            version=self.prompts.version,
            environment_profile=self.environment.id,
            system=prompt,
            system_sha256=_digest(prompt),
        )
        if self.independent_trials:
            data["trial_policy"] = "independent-v1"
        if category == "B":
            data.update(
                platform_version=self.environment.platform.version,
                metadata_search=self.search,
                metadata_search_sha256=_digest(self.search),
                metadata_user=self.prompts.metadata_user,
                metadata_user_sha256=_digest(self.prompts.metadata_user),
            )
        return data


def load_conditions(release: str | None = None, root: Path = PRISM) -> Conditions:
    defaults = releases.defaults(root)
    manifest = releases.manifest(root, release or defaults.default_release)
    p = manifest["generation"]["prompt_profile"]
    e = manifest["evaluation"]["environment_profile"]

    def load(relative, schema, expected):
        profile = releases.read_contract(root, Path(relative), schema)
        if profile.id != expected:
            raise ValueError(f"{relative}: ID профиля не совпадает с именем файла")
        return profile

    prompts = load(f"generation/prompts/{p}.yaml", PromptProfile, p)
    environment = load(f"environments/{e}.yaml", EnvironmentProfile, e)
    categories = set(manifest["evaluation"]["environments"])
    environment.validate_categories(categories)
    if not categories.issubset(prompts.system):
        raise ValueError(f"{p}: отсутствует промпт категории выпуска")

    def render(text):
        if not _template(text, "platform_version"):
            return text.format()
        return text.format(platform_version=environment.platform.version)

    if _template(prompts.metadata_user, "task") != 1:
        raise ValueError("Промпт поиска должен содержать один {task}")
    return Conditions(
        prompts,
        environment,
        {k: render(v) for k, v in prompts.system.items() if k in categories},
        render(prompts.metadata_search) if "B" in categories else "",
        metadata_max_tokens=4096 if manifest["id"] == defaults.legacy_release else 8192,
        independent_trials=manifest["id"] != defaults.legacy_release,
    )
