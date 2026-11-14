"""Чтение YAML-контрактов без молчаливой перезаписи полей."""

from pathlib import Path

import yaml


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(node.value) != len(mapping):
            raise ValueError(f"Повтор ключа YAML в блоке со строки {node.start_mark.line + 1}")
        return mapping


def read_yaml(path: Path):
    with path.open(encoding="utf-8") as stream:
        loader = _Loader(stream)
        try:
            return loader.get_single_data()
        finally:
            loader.dispose()


def validation_issues(error) -> str:
    """Путь и причина без вывода содержимого входного документа."""
    return "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in error.errors())
