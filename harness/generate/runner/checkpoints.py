"""Чтение и атомарная запись результатов генерации без обращения к модели."""

from pathlib import Path

from harness.experiments.paths import run_dir
from harness.utils.json_io import write_json_atomic

from ..hashing import compute_hash
from .results import ExperimentResult, TaskResult


def _child(root: Path, name: str) -> Path:
    path = root / name
    if Path(name).name != name or path.is_symlink():
        raise ValueError("Недопустимый путь к результатам генерации")
    return path


class Checkpoints:
    def __init__(self, root: Path, name: str):
        if not name or name in (".", "..") or Path(name).name != name:
            raise ValueError("Некорректное имя эксперимента")
        self.name = name
        self.summary = _child(root, f"{name}.json")
        self.manifest = (
            _child(root, "manifest.json")
            if root.name == name and root.parent.parent.name == "runs"
            else None
        )
        self.parts = _child(root, f"{name}.parts")

    @classmethod
    def reserve(cls, root: Path, name: str, *, release: str | None = None) -> "Checkpoints":
        """Атомарно занять имя нового прогона, даже если два процесса стартовали в одну секунду."""
        for index in range(10000):
            key = name if not index else f"{name}_{index:04d}"
            candidate = cls(root, key)
            if release:
                if candidate.summary.exists() or candidate.parts.exists():
                    continue
                folder = run_dir(root, release, key)
                try:
                    folder.mkdir(parents=True)
                except FileExistsError:
                    continue
                candidate = cls(folder, key)
                (folder / "logs").mkdir()
                candidate.parts.mkdir()
                return candidate
            if candidate.summary.exists() or any(
                (root / f"{candidate.name}.{kind}.jsonl").exists()
                for kind in ("events", "openrouter")
            ):
                continue
            try:
                candidate.parts.mkdir(parents=True)
            except FileExistsError:
                continue
            return candidate
        raise FileExistsError("Не удалось зарезервировать имя эксперимента")

    def save(self, experiment: ExperimentResult) -> None:
        if experiment.experiment_name != self.name:
            raise ValueError("Имя эксперимента не совпадает с файлом результата")
        self.summary.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.summary, experiment.model_dump())

    def save_part(self, key: str, pair: TaskResult) -> None:
        path = _child(self.parts, f"{pair.task_id}__{key}.json")
        write_json_atomic(path, pair.model_dump())

    def load_part(
        self, task_id: str, key: str, *, model_id: str | None = None
    ) -> TaskResult | None:
        """Только отсутствие файла означает, что пару можно начать с нуля."""
        path = _child(self.parts, f"{task_id}__{key}.json")
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            pair = TaskResult.model_validate_json(raw)
        except ValueError:
            # Ошибка валидации может содержать текст закрытого ответа.
            raise ValueError(f"Повреждена контрольная точка {path.name}") from None
        if pair.task_id != task_id or (model_id is not None and pair.model_id != model_id):
            raise ValueError(f"Контрольная точка не соответствует задаче или модели: {path.name}")
        if not pair.runs or any(r.run_index != i for i, r in enumerate(pair.runs)):
            raise ValueError(f"Нарушена последовательность попыток: {path.name}")
        for run in pair.runs:
            if run.outcome == "solution" and not run.response_hash:
                raise ValueError(f"Нет хеша ответа: {path.name}")
            if run.success and not run.completed:
                run.success = False
                run.error = "пустой ответ модели"
            if (
                run.completed
                and run.response_hash
                and compute_hash(run.response) != run.response_hash
            ):
                raise ValueError(f"Не совпадает хеш ответа: {path.name}")
        return pair


def check_saved_attempts(old: TaskResult, new: TaskResult | None) -> None:
    """Часть может содержать новые попытки, но обязана сохранить готовые ответы сводки."""
    if new is None or len(new.runs) < len(old.runs):
        raise ValueError("Операция потеряет сохранённые попытки")
    if old.route != new.route:
        raise ValueError("Изменился сохранённый маршрут модели")
    for before, after in zip(old.runs, new.runs, strict=False):
        if before.protected and before != after:
            raise ValueError("Изменился сохранённый ответ модели или журнал испытания")
