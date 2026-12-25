"""Проверки структуры документации без установки MkDocs."""

import re
from pathlib import Path

from harness import PRISM
from tools.docs_metadata import REDIRECTS, on_post_build

DOCS = PRISM / "docs"


def test_navigation_covers_published_pages():
    config = (PRISM / "mkdocs.yml").read_text(encoding="utf-8")
    nav = re.findall(r"^ +- .+?: ([\w./-]+\.md)$", config.split("\nnav:\n")[1], re.M)
    pages = {p.relative_to(DOCS).as_posix() for p in DOCS.rglob("*.md")}
    assert len(set(nav)) == len(nav)
    assert set(nav) == pages - {"archive/audit-2026-09.md"}


def test_environment_reference_covers_example():
    example = (PRISM / ".env.example").read_text(encoding="utf-8")
    reference = (DOCS / "reference/environment-variables.md").read_text(encoding="utf-8")
    for key in re.findall(r"^(?:# *)?([A-Z_]+)=", example, re.M):
        assert f"`{key}`" in reference, key


def test_old_urls_preserve_fragments(tmp_path: Path):
    for target in REDIRECTS.values():
        assert (DOCS / f"{target}.md").is_file() or (DOCS / target / "index.md").is_file()
        (tmp_path / target).mkdir(parents=True, exist_ok=True)
        (tmp_path / target / "index.html").touch()
    on_post_build({"site_dir": tmp_path})
    for old, new in REDIRECTS.items():
        html = (tmp_path / old / "index.html").read_text(encoding="utf-8")
        assert f"../{new}/" in html
        assert "location.hash" in html
