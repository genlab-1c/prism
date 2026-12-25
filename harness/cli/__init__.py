"""Точки входа CLI. Разбор аргументов загружается только при вызове."""


def main(argv: list[str] | None = None) -> int:
    from .app import main as run

    return run(argv)


def build_parser():
    from .app import build_parser as create

    return create()
