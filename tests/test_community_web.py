import json

import pytest

from harness import PRISM
from harness.report.web import community_row


def test_naparnik_open_submission():
    entries = json.loads((PRISM / "web/src/data/community-11.json").read_bytes())
    entry = next(item for item in entries if item["model"] == "naparnik-public-api")
    root = PRISM / "results/submissions"
    row = community_row(entry, root)
    assert (len(row["tasks"]), row["attempts"], row["solved"], row["accepted"]) == (16, 32, 13, 10)
    assert row["scores"]["Q"] == pytest.approx(7.4428125)
    assert (row["axes_done"], row["axes_total"]) == (104, 126)
    assert not {"path", "response", "api_requests", "detail"} & row.keys()
    for key in ("submission_sha256", "generation_sha256", "release", "model"):
        with pytest.raises(ValueError):
            community_row({**entry, key: "invalid"}, root)
