"""Подписи страниц MkDocs по данным рабочей копии. Сборка не требует харнесса."""

import shutil
import subprocess
import tomllib
from pathlib import Path

import yaml


def on_config(config):
    root = Path(config["docs_dir"]).parent
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    releases = root / "releases"
    key = yaml.safe_load((releases / "config/defaults.yaml").read_text(encoding="utf-8"))[
        "default_release"
    ]
    ev = yaml.safe_load((releases / f"{key}.yaml").read_text(encoding="utf-8"))["evaluation"]
    config["extra"]["docs_versions"] = {
        "cli": f"Харнесс PRISM {version} · Основной банк {key}",
        "methodology": f"{key} · Конституция SMOP {ev['constitution_version']} · Протокол L1 {ev['protocol_version']}",
    }


def last_commit(path):
    git = shutil.which("git")
    if not git:
        return ""
    log = subprocess.run(  # noqa: S603 — фиксированная команда, путь после --
        [git, "log", "-1", "--format=%cs", "--", path.name],
        cwd=path.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    return log.stdout.strip() if log.returncode == 0 else ""


def directory(nav):
    sections = ['<div class="docs-directory" markdown="1">']
    for item in nav:
        name, entries = next(iter(item.items()))
        if entries == "index.md":
            continue
        sections.extend(['<div markdown="1">', f"## {name}"])
        if isinstance(entries, str):
            entries = [{"История выпусков PRISM": entries}]
        for entry in entries:
            label, href = next(iter(entry.items()))
            if href.startswith("adr/") and href not in {"adr/README.md", "adr/template.md"}:
                continue
            sections.append(f"[{label}]({href})")
        sections.append("</div>")
    sections.append("</div>")
    return "\n\n".join(sections)


def on_page_markdown(markdown, page, config, **kwargs):
    src = page.file.src_uri
    if src == "index.md":
        return markdown.replace("<!-- directory -->", directory(config["nav"]))
    section = src.partition("/")[0]
    versions = config["extra"]["docs_versions"]
    if section in ("cli", "guides") or src == "introduction/getting-started.md":
        label = versions["cli"]
    elif src == "methodology/scoring.md":
        label = "Исторический выпуск PRISM-1.0"
    elif section == "methodology":
        label = versions["methodology"]
    elif section in ("releases", "adr"):
        return markdown
    elif date := last_commit(Path(page.file.abs_src_path)):
        label = f"Последний коммит страницы · {date}"
    else:
        return markdown
    return insert_label(markdown, label)


def insert_label(markdown, label):
    lines = markdown.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("# "):
            lines.insert(i + 1, f"\n<small>{label}</small>\n")
            break
    return "".join(lines)


# Публичные URL прежней структуры MkDocs.
REDIRECTS = {
    "getting-started": "introduction/getting-started",
    "migration": "introduction/migration",
    "configuration": "architecture/configuration",
    "results-format": "architecture/results-format",
    "how-it-works": "methodology/scoring",
    "validity": "methodology/validity",
    "glossary": "reference/glossary",
    "changelog": "archive/changelog",
    "leaderboard": "leaderboards",
    "performance-profiles": "task-authoring/performance",
}


def on_post_build(config, **kwargs):
    site = Path(config["site_dir"])
    for old, new in REDIRECTS.items():
        dest = site / new / "index.html"
        if not dest.is_file():
            raise FileNotFoundError(dest)
        page = site / old / "index.html"
        page.parent.mkdir(exist_ok=True)
        url = f"../{new}/"
        page.write_text(
            '<!doctype html><html lang="ru"><meta charset="utf-8">'
            '<title>Страница перемещена</title><meta name="robots" content="noindex">'
            f'<link rel="canonical" href="{url}">'
            f'<script>location.replace("{url}"+location.search+location.hash)</script>'
            f'<meta http-equiv="refresh" content="0;url={url}">'
            f'<a href="{url}">Перейти к документации</a></html>',
            encoding="utf-8",
        )
