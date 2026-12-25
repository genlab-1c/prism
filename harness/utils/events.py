"""Журнал JSONL и необязательный наблюдатель прогресса одного прогона."""

from contextlib import AbstractContextManager
from datetime import datetime
from threading import RLock

from harness.utils.diagnostics import observe_progress
from harness.utils.json_io import append_jsonl, validate_journal


class Events(AbstractContextManager):
    """Запись и доставка события идут в одном порядке и в том же рабочем потоке."""

    def __init__(self, path, observer=None):
        self.path = path
        self.observer = observer
        self.lock = RLock()
        if path:
            validate_journal(path)
            path.parent.mkdir(parents=True, exist_ok=True)

    def __enter__(self):
        if self.observer is not None:
            self.observer.__enter__()
        return self

    def __exit__(self, *exc):
        if self.observer is not None:
            self.observer.__exit__(*exc)

    def emit(self, event, **fields):
        with self.lock:
            if self.path:
                row = dict(at=datetime.now().astimezone().isoformat(), event=event, **fields)
                append_jsonl(self.path, row)
            observe_progress(event, fields)
            if self.observer is not None:
                self.observer.on_event(event, **fields)
