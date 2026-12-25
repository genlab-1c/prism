"""Проверка режима подсчёта операций в perf.yaml."""

import pytest
from pydantic import ValidationError

from harness.schemas.profiles import TaskPerf


@pytest.mark.parametrize("count", ["sdbl", "register", "rows", "reg_rows"])
def test_profile_preserves_count_mode(count):
    profile = TaskPerf(p_opt=1, sizes=[1, 2, 4], call="{{ENTRY}}()", count=count)
    assert profile.count == count


def test_profile_rejects_unknown_count_mode():
    with pytest.raises(ValidationError, match=r"perf\.count"):
        TaskPerf(p_opt=1, sizes=[1, 2, 4], call="{{ENTRY}}()", count="row")
