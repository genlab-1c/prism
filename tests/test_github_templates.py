"""Локальная сверка ссылок и полей публичных форм без обращений к GitHub."""

import re
from urllib.parse import unquote

import yaml

from harness import PRISM

GITHUB = PRISM / ".github"
TEMPLATES = GITHUB / "ISSUE_TEMPLATE"
GUIDE = (PRISM / "CONTRIBUTING.md").read_text(encoding="utf-8")


def test_issue_forms_are_reachable_and_have_unique_fields():
    forms = {p.name for p in TEMPLATES.glob("*.yml")} - {"config.yml"}
    assert forms == set(re.findall(r"issues/new\?template=([\w-]+\.yml)", GUIDE))
    for name in forms:
        form = yaml.safe_load((TEMPLATES / name).read_text(encoding="utf-8"))
        fields = [item for item in form["body"] if item["type"] != "markdown"]
        ids = [item["id"] for item in fields]
        labels = [item["attributes"]["label"] for item in fields]
        assert len(set(ids)) == len(set(labels)) == len(fields), name
        assert any(item.get("validations", {}).get("required") for item in fields), name
        assert "holdout" in form["body"][0]["attributes"]["value"], name


def test_contribution_links_and_funding():
    config = yaml.safe_load((TEMPLATES / "config.yml").read_text(encoding="utf-8"))
    links = re.findall(r"\]\(([^)]+)\)", GUIDE)
    links.extend(link["url"] for link in config["contact_links"])
    for url in links:
        path, _, anchor = (
            unquote(url)
            .removeprefix("https://github.com/genlab-1c/prism/blob/main/")
            .partition("#")
        )
        if "://" in path:
            continue
        target = PRISM / (path or "CONTRIBUTING.md")
        assert target.is_file(), url
        if anchor:
            headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
            assert anchor in {h.lower().replace("`", "").replace(" ", "-") for h in headings}, url
    funding = yaml.safe_load((GITHUB / "FUNDING.yml").read_text(encoding="utf-8"))
    assert funding["custom"][0] in links
