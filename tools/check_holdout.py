"""Проверка файлов перед публикацией. Не требует доступа к закрытому банку."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from dotenv import dotenv_values

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.bank import releases
from harness.utils.yaml import read_yaml

_TASK_ID = re.compile(r"(?<![A-Z0-9])(?:P11-\d+|P\d+-\d+-\d{3,})")
_PRIVATE_SPLIT = re.compile(
    r"""(?m)(?:^|[\s,{\[])(?:["']split["']|split)\s*:\s*"""
    r"""(?:["'](?:holdout|all)["']|(?:holdout|all)(?=[\s,}\]]|$))"""
)


def _contains_private_data(text: str, allowed: set[str], markers: set[str]) -> bool:
    return any(match[0] not in allowed for match in _TASK_ID.finditer(text)) or any(
        marker in text for marker in markers
    )


def check(root: Path, paths: list[Path]) -> list[Path]:
    root = root.resolve()
    private = os.getenv("PRISM_HOLDOUT_ROOT") or dotenv_values(root / ".env").get(
        "PRISM_HOLDOUT_ROOT"
    )
    markers, protected = set(), set()
    allowed = {}
    banks = set()
    for data in releases.registered(root):
        bank = root / "tasks" / data["family"] / data["version"]
        if bank.resolve() != bank or not bank.is_relative_to(root / "tasks"):
            raise ValueError("Недопустимый путь банка")
        banks.add(bank)
        seen = set()
        for file in releases.package_paths(root, data):
            folder = file.parent
            task_id = read_yaml(file)["id"]
            if not folder.is_relative_to(root / "tasks" / data["family"]):
                raise ValueError("Недопустимый путь задачи в открытом банке")
            if task_id in seen or allowed.setdefault(task_id, folder) != folder:
                raise ValueError("Повтор задачи в открытом банке")
            seen.add(task_id)
        if "holdout" not in data:
            continue
        if set(data["holdout"]) - {"count", "target", "test_cases"}:
            raise ValueError("В открытом манифесте есть лишние поля holdout")
        protected.add(data["id"])
        if not private or not (Path(private) / "releases" / f"{data['id']}.yaml").is_file():
            continue
        base = Path(private).resolve()
        hidden = releases.private_manifest(base, data)
        for file in releases.package_paths(base, hidden):
            folder = file.parent
            task = read_yaml(file)
            markers.add(folder.name)
            markers.add(folder.name.partition("_")[2] or folder.name)
            for value in (task["name"], task["prompt"], (folder / "canonical.bsl").read_text()):
                if len(value.strip()) >= 24:
                    markers.add(value.strip())
    dirs = set(allowed.values())
    allowed = set(allowed)
    blocked = []
    for path in paths:
        path = root / path
        rel = path.relative_to(root)
        # Не читать через ссылку на внешнюю папку или путь с выходом из дерева.
        if ".." in rel.parts or path.parent.resolve() != path.parent:
            blocked.append(rel)
            continue
        if path.is_symlink() and (
            rel.parts[0] in {"results", "tasks", "releases"}
            or not path.resolve().is_relative_to(root)
        ):
            blocked.append(rel)
            continue
        if not path.is_file():
            continue
        # Имя может раскрыть задачу даже у бинарного вложения.
        if _contains_private_data(str(rel), allowed, markers):
            blocked.append(rel)
            continue
        if rel.parts[:2] == ("tasks", "prism1_1") or (
            rel.parts[0] == "tasks"
            and (
                any(path.is_relative_to(bank) and path.parent != bank for bank in banks)
                or path.name == "task.yaml"
            )
            and dirs.isdisjoint(path.parents)
        ):
            blocked.append(rel)
            continue
        if rel.parts[0] in {"work", "runs", ".secrets"} or (
            rel.parts[0] == "results"
            and (
                rel.parts[1] in {"runs", "registry"}
                or ".revisions" in rel.parts
                or any(f"_{release}_" in str(rel) for release in protected)
                or path.suffix.lower() in {".log", ".jsonl"}
            )
        ):
            blocked.append(rel)
            continue
        if path.suffix.lower() not in {
            ".csv",
            ".tsv",
            ".json",
            ".jsonl",
            ".md",
            ".yaml",
            ".yml",
            ".bsl",
            ".txt",
            ".log",
            ".py",
            ".js",
            ".mjs",
            ".ts",
            ".jsx",
            ".tsx",
            ".html",
            ".astro",
        }:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if (
            _contains_private_data(text, allowed, markers)
            or _PRIVATE_SPLIT.search(text)
            or re.search(r"(?m)^PRISM_HOLDOUT_ROOT\s*=\s*/", text)
        ):
            blocked.append(rel)
    return blocked


if __name__ == "__main__":
    bad = check(Path.cwd(), [Path(p) for p in sys.argv[1:]])
    if bad:
        print("Публикация заблокирована. Проверьте раздел и содержимое файлов:")
        print(*bad, sep="\n")
        raise SystemExit(1)
