"""Стоимость прогона по датированной таблице цен (generation/pricing.yaml).

Цены — волатильные данные, поэтому отдельной датированной таблицей, а не в каталоге
моделей. Это операционный слой (учёт денег), он НЕ влияет на баллы SMOP: метрика
считается из ответов модели, а не из их стоимости.

Модель без цены → стоимость 0 + флаг known()=False (раннер предупредит). Так бюджет
честно недосчитан, а не врёт фиктивным числом.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from pydantic import BaseModel

from harness import PRISM
from harness.generate.config import load_catalog
from harness.utils.yaml import read_yaml

# Фиксированный курс представления, как на витрине. Внутренние бюджеты остаются в USD.
RUB_PER_USD = json.loads((PRISM / "generation/currency.json").read_text(encoding="utf-8"))[
    "rub_per_usd"
]
if type(RUB_PER_USD) not in (int, float) or not math.isfinite(RUB_PER_USD) or RUB_PER_USD <= 0:
    raise ValueError("currency.json: курс rub_per_usd должен быть положительным числом")


def rubles(usd: float, rate: float = RUB_PER_USD) -> str:
    return f"{usd * rate:.4f} ₽"


_PER = 1_000_000  # цены публикуют за 1М токенов


class PriceTable(BaseModel):
    """Снимок цен: дата + {id модели: {input, output}} USD за 1М токенов."""

    as_of: str = ""
    source: str = ""
    prices: dict[str, dict[str, float]] = {}

    def known(self, model_id: str) -> bool:
        return model_id in self.prices

    def cost(
        self, model_id: str, tokens_input: int, tokens_output: int
    ) -> tuple[float, float, float]:
        """(стоимость_вход, стоимость_выход, итого) в USD. Нет цены → нули."""
        p = self.prices.get(model_id)
        if not p:
            return 0.0, 0.0, 0.0
        ci = tokens_input / _PER * p.get("input", 0.0)
        co = tokens_output / _PER * p.get("output", 0.0)
        return ci, co, ci + co


def load_pricing(root: Path = PRISM) -> PriceTable:
    path = root / "generation" / "pricing.yaml"
    if not path.exists():
        return PriceTable()
    data = read_yaml(path) or {}
    catalog = load_catalog(root)
    prices = data["prices"]
    routes = {f"{m['model_key']}@{m['provider']}": m["id"] for m in catalog.values()}
    if prices.keys() != routes.keys():
        raise ValueError(f"Тарифы и маршруты расходятся: {sorted(prices.keys() ^ routes.keys())}")
    for route, rates in prices.items():
        if (
            not isinstance(rates, dict)
            or set(rates) != {"input", "output"}
            or any(
                type(n) not in (float, int) or not math.isfinite(n) or n < 0 for n in rates.values()
            )
        ):
            raise ValueError(f"Некорректный тариф для {route}")
    data["prices"] = {routes[k]: v for k, v in prices.items()}
    return PriceTable(**{k: data[k] for k in ("as_of", "source", "prices") if k in data})
