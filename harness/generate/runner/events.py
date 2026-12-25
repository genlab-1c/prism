"""События генерации без промптов, ключей и ответов."""

from harness.utils.events import Events


class GenerationEvents(Events):
    def __init__(self, path, observer, done_pairs, done_runs):
        super().__init__(path, observer)
        self.done_pairs = done_pairs
        self.done_runs = done_runs
        self.runs = {}

    def __enter__(self):
        super().__enter__()
        self.emit(
            "resume_start",
            task_id="",
            model_key="",
            pairs_done=self.done_pairs,
            runs_done=self.done_runs,
        )
        return self

    def pair_start(self, task_id, task_name, model_key, model_name, runs):
        self.emit(
            "pair_start",
            task_id=task_id,
            task_name=task_name,
            model_key=model_key,
            model_name=model_name,
            runs=runs,
        )

    def stage(self, task_id, model_key, run, stage):
        self.runs[task_id, model_key] = run
        self.emit("stage", task_id=task_id, model_key=model_key, run=run, stage=stage)

    def tool(self, task_id, model_key, label):
        self.emit(
            "tool",
            task_id=task_id,
            model_key=model_key,
            run=self.runs[task_id, model_key],
            summary=label,
        )

    def usage(self, task_id, model_key, tokens_input, tokens_output, cost):
        self.emit(
            "usage",
            task_id=task_id,
            model_key=model_key,
            tokens_input=tokens_input,
            tokens_output=tokens_output,
            cost=cost,
        )

    def run_done(self, task_id, model_key, run, success):
        self.emit("run_done", task_id=task_id, model_key=model_key, run=run, success=success)

    def pair_done(self, task_id, model_key, success):
        self.runs.pop((task_id, model_key), None)
        self.emit("pair_done", task_id=task_id, model_key=model_key, success=success)
