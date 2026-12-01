"""События оценки. В журнал не попадают код, тесты и ответы моделей."""

from harness.score.metrics import load_error_taxonomy
from harness.stats.funnel import run_outcome
from harness.utils.events import Events


def infra(run, taxonomy=None):
    if taxonomy is None:
        taxonomy = load_error_taxonomy()
    return (run_outcome(run, taxonomy) or {}).get("blame") == "infra"


class ScoreEvents(Events):
    def __init__(self, total, path, observer=None):
        super().__init__(path, observer)
        self.total = total
        self.taxonomy = load_error_taxonomy()

    def set_phase(self, phase):
        self.emit("phase", candidate="", stage=phase, total=self.total)

    def start(self, rec):
        tr = rec["tr"]
        label = f"{tr['task_id']} · {tr['model_name'].removesuffix(' (OpenRouter)')} · №{rec['r']['run_index'] + 1}"
        self.emit("start", candidate=rec["fname"], label=label, name=rec["task"].name)

    def stage(self, key, stage):
        self.emit("stage", candidate=key, stage=stage)

    def axis_done(self, key, axis, score, detail):
        counts = {}
        if axis == "M":
            for k in ("passed", "total"):
                counts[k] = detail.get("meaning_" + k, detail.get(k))
        self.emit("axis_done", candidate=key, axis=axis, score=score, **counts)

    def finish(self, key, run):
        self.emit(
            "done", candidate=key, scores=run["scores"].copy(), infra=infra(run, self.taxonomy)
        )
