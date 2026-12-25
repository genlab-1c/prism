"""Проверки тарифов по маршрутам и явного выбора валюты."""

import json

import pytest

from harness.cli.app import main
from harness.generate.usage import pricing


def test_currency_budget(capsys):
    plan = ["run", "--category", "B", "--models", "glm-5.3-flash@openrouter", "--dry-run", "--json"]
    assert main(plan + ["--max-cost-rub", str(pricing.RUB_PER_USD)]) == 0
    assert json.loads(capsys.readouterr().out)["plan"]["max_cost"] == 1
    assert main(plan + ["--max-cost", "1", "--max-cost-rub", "10"]) != 0


def test_route_prices(monkeypatch, tmp_path):
    catalog = {key: dict(model_key="model", provider=key, id=key) for key in ("first", "second")}
    monkeypatch.setattr(pricing, "load_catalog", lambda root: catalog)
    path = tmp_path / "generation" / "pricing.yaml"
    path.parent.mkdir()
    rates = {"model@first": {"input": 1, "output": 2}, "model@second": {"input": 3, "output": 4}}

    def save():
        path.write_text(json.dumps({"prices": rates}))

    save()
    table = pricing.load_pricing(tmp_path)
    assert table.cost("first", 1_000_000, 1_000_000)[2] == 3
    assert table.cost("second", 1_000_000, 1_000_000)[2] == 7
    rates["model@first"]["input"] = -1
    save()
    with pytest.raises(ValueError, match="Некорректный тариф"):
        pricing.load_pricing(tmp_path)
    del rates["model@first"]
    save()
    with pytest.raises(ValueError, match="расходятся"):
        pricing.load_pricing(tmp_path)
