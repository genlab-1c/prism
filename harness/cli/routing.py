"""Общие правила разбора аргументов и группировка команд."""

import argparse
import sys

GROUPS = (
    ("Начало работы", "doctor releases tasks models providers ping"),
    ("Эксперименты", "run experiments status logs resume stop"),
    ("Результаты", "leaderboard results usage errors artifacts"),
    ("Отдельные этапы", "generate score"),
    ("Проверка и обслуживание", "check audit rebuild holdout"),
    ("Документация и публикация", "docs charts submit publish"),
)


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def parse_args(self, args=None, namespace=None):
        raw = sys.argv[1:] if args is None else args
        seen = set()
        for argument in raw:
            if argument == "--":
                break
            if argument.startswith("--"):
                flag = argument.partition("=")[0]
                if flag == "--task":
                    flag = "--tasks"
                if flag in seen:
                    self.error(f"Повтор параметра {flag}. Укажите значения после одного флага.")
                seen.add(flag)
        result = super().parse_args(raw, namespace)
        for key in ("models", "tasks", "task"):
            values = getattr(result, key, None)
            if isinstance(values, list) and len(values) != len(set(values)):
                self.error(f"Повтор значения в --{'models' if key == 'models' else 'tasks'}")
        for key in ("run", "runs", "concurrency", "score_concurrency", "top"):
            value = getattr(result, key, None)
            if value is not None and value < 1:
                self.error(f"--{key.replace('_', '-')} должен быть больше нуля")
        if getattr(result, "json", False) and getattr(result, "details", False):
            self.error(
                "--details показывает прогресс в терминале. Для JSON используйте prism logs ID --json"
            )
        return result


class MainParser(Parser):
    def add_subparsers(self, **kwargs):
        self.commands = super().add_subparsers(parser_class=Parser, **kwargs)
        return self.commands

    def format_help(self):
        descriptions = {a.dest: a.help for a in self.commands._choices_actions}
        lines = [
            self.description,
            "",
            "prism <команда> [параметры]    --help  справка    --version  версия",
        ]
        for title, names in GROUPS:
            lines.extend(["", title])
            for name in names.split():
                lines.append(f"  {name:<14}{descriptions[name]}")
        lines.extend(["", self.epilog, ""])
        return "\n".join(lines)


def add_json_options(sub):
    for key in (
        "generate",
        "score",
        "run",
        "experiments",
        "status",
        "logs",
        "results",
        "errors",
        "usage",
        "resume",
        "stop",
        "tasks",
        "models",
        "providers",
        "doctor",
        "audit",
        "leaderboard",
        "releases",
        "check",
    ):
        sub.choices[key].add_argument(
            "--json", action="store_true", help="структурированный вывод для автоматизации"
        )
