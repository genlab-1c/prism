"""Профиль действует в пределах одной проверки, включая её рабочие потоки."""

from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass

from harness.schemas.environment import EnvironmentProfile


@dataclass(frozen=True)
class Runtime:
    profile: EnvironmentProfile
    image_id: str | None = None


_active: ContextVar[Runtime | None] = ContextVar("prism_runtime", default=None)


def current():
    return _active.get()


@contextmanager
def activate(profile, image_id=None):
    token = _active.set(Runtime(profile, image_id))
    try:
        yield
    finally:
        _active.reset(token)


def in_worker(fn):
    """Каждый поток получает собственную копию контекста текущего измерения."""
    ctx = copy_context()
    return lambda item: ctx.copy().run(fn, item)
