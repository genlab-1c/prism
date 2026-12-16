"""Манифест выпуска выбирает профиль промптов и требования к платформе."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from string import Formatter

from harness import PRISM
from harness.bank import releases
from harness.schemas.environment import DiscoveryPrompt, EnvironmentProfile, PromptProfile
from harness.schemas.releases import ContextProfile, ProfileRef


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
    params: ProfileRef
    context: ContextProfile | None
    discovery: DiscoveryPrompt | None
    independent_trials: bool = False

    @property
    def metadata_max_tokens(self):
        if not self.context:
            raise ValueError("Для выпуска не предусмотрен поиск метаданных")
        return self.context.limits.max_tokens

    def snapshot(self, category):
        prompt = self.system[category]
        data = dict(
            id=self.prompts.id,
            version=self.prompts.version,
            params=self.params.model_dump(),
            environment_profile=self.environment.id,
            system=prompt,
            system_sha256=_digest(prompt),
        )
        if self.independent_trials:
            data["trial_policy"] = "independent-v1"
        if category == "B":
            if not self.context or not self.discovery:
                raise ValueError("Отсутствует профиль поиска для категории B")
            data.update(
                context=self.context.model_dump(),
                platform_version=self.environment.platform.version,
                metadata_search=self.search,
                metadata_search_sha256=_digest(self.search),
                metadata_user=self.discovery.metadata_user,
                metadata_user_sha256=_digest(self.discovery.metadata_user),
            )
        return data


def load_conditions(release: str | None = None, root: Path = PRISM) -> Conditions:
    defaults = releases.defaults(root)
    manifest = releases.manifest(root, release or defaults.default_release)
    gen = manifest["generation"]
    e = manifest["evaluation"]["environment_profile"]
    prompts = releases.read_profile(root, "prompts/code", gen["prompts"], PromptProfile)
    environment = releases.read_contract(
        root, Path("environments") / f"{e}.yaml", EnvironmentProfile
    )
    if environment.id != e:
        raise ValueError(f"{e}: ID окружения не совпадает с именем файла")
    context = releases.context_profile(root, gen)
    discovery = None
    if context:
        from harness.generate.context.registry import strategy_for

        strategy_for(context.strategy)
        discovery = releases.read_profile(
            root, "prompts/discovery", context.prompt.model_dump(), DiscoveryPrompt
        )
        if discovery.interface != context.strategy:
            raise ValueError("Инструменты поиска несовместимы с профилем промптов")
        if _template(discovery.metadata_user, "task") != 1:
            raise ValueError("Промпт поиска должен содержать один {task}")
    categories = set(manifest["evaluation"]["environments"])
    environment.validate_categories(categories)
    if not categories.issubset(prompts.system):
        raise ValueError(f"{prompts.id}: отсутствует промпт категории выпуска")

    def render(text):
        if not _template(text, "platform_version"):
            return text.format()
        return text.format(platform_version=environment.platform.version)

    return Conditions(
        prompts=prompts,
        environment=environment,
        system={k: render(v) for k, v in prompts.system.items() if k in categories},
        search=render(discovery.metadata_search) if discovery else "",
        params=ProfileRef.model_validate(gen["params"]),
        context=context,
        discovery=discovery,
        independent_trials=manifest["id"] != defaults.legacy_release,
    )
